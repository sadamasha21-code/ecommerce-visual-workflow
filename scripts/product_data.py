"""Normalize local UnoPim exports and explicit product cards. Re-open asset snapshots without rescanning."""
import argparse
import copy
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata
from urllib.parse import urlparse

from claim_checks import visible_text


MEDIA_FIELDS = {'image': 'whole', 'images': 'angle', 'gallery': 'angle',
                'main_image': 'whole', 'detail_image': 'detail', 'package_image': 'package'}
BASE_FIELDS = {'sku', 'parent', 'category', 'categories', 'family', 'attribute_family',
               'type', 'status', 'channel', 'locale', 'variant_structure', 'configurable_attributes'}
IDENTITY = ('sku', 'parent', 'demo_only', 'locked_features', 'confirmed', 'unknown', 'color',
            'variant', 'variant_id', 'color_code', 'variant_structure', 'configurable_attributes')


def digest(path):
    with Path(path).open('rb') as stream:
        checksum = hashlib.sha256()
        for part in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(part)
    return checksum.hexdigest()


def locale_code(value):
    if not visible_text(value):
        raise ValueError('Locale must be a non-empty string')
    parts = value.strip().replace('_', '-').split('-')
    return '-'.join([parts[0].lower(), *[p.upper() if len(p) == 2 else p.title() for p in parts[1:]]])


def mapping(value, field):
    if value is None or value == []:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f'{field} must be an object')
    return copy.deepcopy(value)


def localized(value):
    result = {}
    for locale, fields in mapping(value, 'localized').items():
        key = locale_code(locale)
        entry = mapping(fields, locale)
        if key in result and result[key] != entry:
            raise ValueError(f'Conflicting values for locale {key}')
        result[key] = entry
    return result


def scopes(product):
    yield 'common', product['common'], None, None
    for locale, fields in product['localized'].items():
        yield f'localized/{locale}', fields, None, locale
    for channel, block in product['channels'].items():
        yield f'channels/{channel}/common', block['common'], channel, None
        for locale, fields in block['locales'].items():
            yield f'channels/{channel}/locales/{locale}', fields, channel, locale


def _merge(dest, new, scope):
    for key, value in new.items():
        if key in dest and (type(dest[key]) != type(value) or dest[key] != value):
            raise ValueError(f'Conflicting values for {scope}/{key}')
        dest[key] = value


def _identity(product, record, pointer):
    base = product['common']
    for k in (*IDENTITY, 'name'):
        if k=='demo_only' and record.get(k) is False and k not in base:
            # False is a default on re-open. It must not create a new common field.
            continue
        if k in record and k not in ('sku', 'parent', 'variant_structure', 'configurable_attributes'):
            _merge(base, {k: record[k]}, pointer + '/common')
    known = {k: (v, pointer+'/'+k) for k, v in product.items() if k in IDENTITY and v is not None}
    if 'demo_only' in record:
        known['demo_only']=(record['demo_only'],pointer+'/demo_only')
    for scope, values, _, _ in scopes(product):
        for key in IDENTITY:
            if key not in values:
                continue
            value = values[key]
            path = f'{pointer}/{scope}/{key}'
            if key == 'demo_only' and type(value) is not bool:
                raise ValueError(f'{path} must be a boolean')
            if key == 'sku' and type(value) in (int, str):
                value = str(value).strip()
                values[key] = value
            if key in known and (type(value) != type(known[key][0]) or value != known[key][0]):
                raise ValueError(f'Identity mismatch {known[key][1]}={known[key][0]!r} vs {path}={value!r}')
            known.setdefault(key, (value, path))
    for k in ('name', 'locked_features', 'confirmed', 'unknown', 'demo_only', 'color', 'variant', 'variant_id', 'color_code'):
        if k in base:
            product[k] = copy.deepcopy(base[k])
    if 'demo_only' in known:
        product['demo_only'] = known['demo_only'][0]
    if product.get('demo_only') is None:
        product['demo_only'] = False
    if 'locked_features' in product and (not isinstance(product['locked_features'], list)
                                         or not all(map(visible_text, product['locked_features']))):
        raise ValueError(f'{pointer}/locked_features must be a list of labels')
    if not all(isinstance(v,dict) for v in product['evidence']):
        raise ValueError(f'{pointer}/evidence must contain source records')
    for rec in product['evidence']:
        if isinstance(rec, dict) and str(rec.get('sku', product['sku'])) != product['sku']:
            raise ValueError(f'{pointer}/evidence/sku disagrees with {pointer}/sku')


def asset_records(raw, sku, root, field, channel=None, locale=None, role='angle', *,
                  frozen=False, path_map=None):
    if raw in (None, '', []):
        return []
    items = raw if isinstance(raw, list) else [raw]
    result = []
    for i, item in enumerate(items):
        where = f'{field}[{i}]'
        if not (visible_text(item) or isinstance(item, dict)):
            raise ValueError(f'{where} must be a path or an asset object')
        asset = copy.deepcopy(item) if isinstance(item, dict) else {'file': item}
        if str(asset.get('sku', sku)) != sku:
            raise ValueError(f'{where}/sku differs from product {sku}')
        asset.update(sku=sku, role=asset.get('role', role))
        if not visible_text(asset['role']):
            raise ValueError(f'{where}/role is empty')
        if not frozen:
            asset.update(source_field=field, source_fields=[field])
            asset.pop('original_indices',None)
        if 'asset_id' in asset and not visible_text(asset['asset_id']):
            raise ValueError(f'{where}/asset_id must be a non-empty string')
        if asset.get('locale') is not None:
            asset['locale'] = locale_code(asset['locale'])
        for key, enclosing in (('locale', locale), ('channel', channel)):
            value = asset.get(key)
            if value is not None and (not visible_text(value) or enclosing and value != enclosing):
                raise ValueError(f'{where}/{key}={value!r} conflicts with {field}={enclosing!r}')
            if enclosing:
                asset[key] = enclosing
        if asset.get('market') is not None and not visible_text(asset['market']):
            raise ValueError(f'{where}/market is empty')
        filename = asset.get('file') or asset.get('path') or asset.get('url')
        if not visible_text(filename):
            raise ValueError(f'Asset has no file or URL for {sku} at {where}')
        if urlparse(filename).scheme in ('http', 'https'):
            asset.update(file=filename, status='remote_reference')
        else:
            # An explicit remap takes an old ID or absolute path. Never search the new directory.
            replacement = (path_map or {}).get(asset.get('asset_id'), (path_map or {}).get(filename))
            if replacement is not None and (not frozen or not asset.get('sha256')):
                raise ValueError(f'{where} remap requires a frozen source checksum')
            if frozen and not Path(filename).is_absolute() and replacement is None:
                asset.update(file=filename, status='needs_relocation')
            else:
                path = (root / (replacement or filename)).resolve()
                asset['file'] = str(path)
                if not path.is_file():
                    asset['status'] = 'missing'
                elif frozen and not asset.get('sha256'):
                    asset['status'] = 'needs_verification'
                else:
                    checksum = digest(path)
                    if asset.get('sha256') and asset['sha256'] != checksum:
                        raise ValueError(f'{where} asset checksum differs for {path.name}')
                    asset.update(sha256=checksum, status='local_verified')
        asset.setdefault('verified', [])
        for k in ('verified','unit_checked_for'):
            if k in asset and (not isinstance(asset[k], list) or not all(map(visible_text, asset[k]))):
                raise ValueError(f'{where}/{k} must be an array of strings')
        result.append(asset)
    return result


def _bind_assets(rows, frozen):
    """Physical digest identifies bytes; asset_id identifies the independently scoped use."""
    result, seen, ids, identity_keys = [], {}, set(), []
    for ordinal, row in enumerate(rows):
        identifier = row.get('sha256') or row['file']
        row['content_id'] = identifier
        key = json.dumps([identifier, row['sku'], row['role'], row.get('channel'), row.get('locale'),
                          row.get('market'), row.get('crop'), row.get('license_scope')],
                         ensure_ascii=False, sort_keys=True)
        if not frozen and key in seen:
            previous = seen[key]
            for k in ('verified', 'source_fields', 'unit_checked_for'):
                if k in row:
                    previous[k] = list(dict.fromkeys([*previous.get(k, []), *row[k]]))
            for k,v in row.items():
                if k in ('file','url','path','source_field','source_fields','verified','unit_checked_for'):
                    continue
                if k in previous and previous[k] != v:
                    raise ValueError(f'Conflicting {k} in {previous["source_field"]} and {row["source_field"]}')
                previous[k] = v
            previous['original_indices'].append(ordinal)
            continue
        seen[key] = row
        if not frozen:
            row['original_indices'] = [ordinal]
        else:
            row.setdefault('original_indices', [ordinal])
        result.append(row)
        identity_keys.append(key)
    # Fill a missing identifier only after merging complementary declarations.
    # An earlier generated ID must not collide with a later explicit one.
    for key,row in zip(identity_keys,result):
        row.setdefault('asset_id', 'a-' + hashlib.sha256(key.encode('utf8')).hexdigest()[:24])
        if not visible_text(row['asset_id']) or row['asset_id'] in ids:
            raise ValueError(f'Duplicate or empty asset_id {row["asset_id"]}')
        ids.add(row['asset_id'])
    return result


def normalize(record, source, pointer, media_fields, *, frozen=False, path_map=None):
    if not isinstance(record, dict):
        raise ValueError(f'{pointer} must be an object')
    values = mapping(record.get('values'), 'values')
    common = mapping(values.get('common'), 'values/common')
    _merge(common, mapping(record.get('common'), 'common'), 'common')
    raw_sku = record.get('sku', common.get('sku'))
    if type(raw_sku) not in (int,str) or not visible_text(str(raw_sku)):
        raise ValueError(f'Missing SKU at {pointer}')
    sku = str(raw_sku).strip()
    locales = localized(values.get('locale_specific'))
    for key, fields in localized(record.get('localized')).items():
        _merge(locales.setdefault(key, {}), fields, 'localized/'+key)
    channels = {}
    for channel, block in mapping(record.get('channels'), 'channels').items():
        block = mapping(block, channel)
        channels[channel] = {'common': mapping(block.get('common'), channel),
                             'locales': localized(block.get('locales'))}
    for channel, fields in mapping(values.get('channel_specific'), 'channel_specific').items():
        _merge(channels.setdefault(channel, {'common': {}, 'locales': {}})['common'], mapping(fields, channel), channel)
    for channel, fields in mapping(values.get('channel_locale_specific'), 'channel_locale_specific').items():
        track = channels.setdefault(channel, {'common': {}, 'locales': {}})['locales']
        for loc, data in localized(fields).items():
            _merge(track.setdefault(loc, {}), data, f'{channel}/{loc}')
    categories = record.get('categories', values.get('categories', []))
    if isinstance(categories, str):
        categories = [x.strip() for x in categories.split(',') if x.strip()]
    if not isinstance(record.get('evidence', []),list) or not isinstance(record.get('warnings', []),list):
        raise ValueError(f'{pointer} evidence and warnings must be arrays')
    product = dict(sku=sku, parent=record.get('parent'), category=record.get('category'),
                   categories=categories, family=record.get('family', record.get('attribute_family')),
                   type=record.get('type'), status=record.get('status'),
                   variant_structure=copy.deepcopy(record.get('variant_structure')),
                   variants=copy.deepcopy(record.get('variants', [])),
                   configurable_attributes=copy.deepcopy(record.get('configurable_attributes', [])),
                   common=common, localized=locales, channels=channels,
                   assets=[], evidence=copy.deepcopy(record.get('evidence', [])),
                   warnings=list(record.get('warnings', [])))
    _identity(product, record, pointer)
    def category(value):
        if isinstance(value,str):
            value=value.strip()
            if re.fullmatch(r'[a-zA-Z]\d+',value):
                return value.upper()
        return value
    requested=category(product['category'])
    mapped=category(common.get('research_category'))
    product['category'] = requested or mapped
    # A localized category is never a substitute for the SKU's global mapping.
    # Check all declarations so changing the target cannot change its identity.
    known = product['category']
    origin = 'category' if requested else 'common/research_category'
    for scope, fields, _, _ in scopes(product):
        tag = category(fields.get('research_category'))
        if not tag:
            continue
        if known and known != tag:
            raise ValueError(f'{pointer}/{origin} conflicts with {pointer}/{scope}/research_category')
        if not known:
            known, origin = tag, scope+'/research_category'
    if product['category'] is None:
        product['warnings'].append('Local research category requires mapping from source categories.')
    if product['parent']:
        product['warnings'].append('Parent relation retained. Parent assets are not inherited automatically.')
    if not frozen:
        source_sha = digest(source)
        for scope, fields, channel, locale in scopes(product):
            for key, value in fields.items():
                product['evidence'].append({'field': f'{scope}/{key}', 'source_file': str(source),
                                            'source_pointer': pointer, 'source_sha256': source_sha})
                if key in media_fields:
                    product['assets'].extend(asset_records(value, sku, source.parent, f'{scope}/{key}',
                                                           channel, locale, media_fields[key]))
    product['assets'].extend(asset_records(record.get('assets', []), sku, source.parent, 'assets',
                                          frozen=frozen, path_map=path_map))
    product['assets'] = _bind_assets(product['assets'], frozen)
    if not all(map(visible_text, product['warnings'])):
        raise ValueError(f'{pointer}/warnings must contain strings')
    product['warnings'] = [w for w in product['warnings'] if not re.fullmatch(
        r"Asset .* is (missing|needs_verification|needs_relocation|remote_reference)\.",w)]
    for asset in product['assets']:
        if asset['status'] != 'local_verified':
            product['warnings'].append(f"Asset {asset['file']} is {asset['status']}.")
    product['warnings'] = list(dict.fromkeys(product['warnings']))
    return product


def csv_products(path, media_fields=None):
    media_fields = MEDIA_FIELDS if media_fields is None else media_fields
    products = {}
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream)
        headings = [unicodedata.normalize('NFKC', k).strip() for k in next(reader, [])]
        positions = {}
        for i,k in enumerate(headings,1):
            canonical = k.casefold()
            if not visible_text(k) or canonical in positions:
                raise ValueError(f'CSV row 1 has invalid header {k!r} in columns {positions.get(canonical)} and {i}')
            positions[canonical] = i
        if 'sku' not in headings:
            raise ValueError('CSV requires the sku header')
        for cells in reader:
            if not cells:
                continue
            number = reader.line_num
            if len(cells) != len(headings):
                raise ValueError(f'CSV row {number} differs from header column count')
            row = dict(zip(headings,cells))
            sku = row.get('sku','').strip()
            if not visible_text(sku):
                raise ValueError(f'CSV row {number} has no SKU')
            record = products.setdefault(sku, {'sku': sku, 'common': {}, 'localized': {}, 'channels': {}})
            for key in BASE_FIELDS - {'sku', 'channel', 'locale'}:
                value = row.get(key)
                if value:
                    if key in record and record[key] != value:
                        raise ValueError(f'CSV row {number} contains conflicting {key} for {sku}')
                    record[key] = value
            channel, locale = row.get('channel', '').strip(), row.get('locale', '').strip()
            channel = '' if channel == '<all_channels>' else channel
            locale = '' if locale == '<all_locales>' else locale
            if channel:
                block = record['channels'].setdefault(channel, {'common': {}, 'locales': {}})
                target = block['locales'].setdefault(locale_code(locale), {}) if locale else block['common']
            else:
                target = record['localized'].setdefault(locale_code(locale), {}) if locale else record['common']
            for key, value in row.items():
                if key in BASE_FIELDS or value in (None, ''):
                    continue
                if key in media_fields and value.lstrip().startswith(('[','{')):
                    # Parse only media cells, with the same validation as native
                    # cards. Keep ordinary paths such as "[blue]front.jpg".
                    cell = value.strip()
                    if cell.endswith((']', '}')) or re.match(r'[\[{]\s*["{]', cell):
                        try:
                            value = json.loads(cell)
                        except json.JSONDecodeError as exc:
                            raise ValueError(f'CSV row {number} invalid media JSON in {key}') from exc
                if key in target and target[key] != value:
                    raise ValueError(f'CSV row {number} contains conflicting {key} for {sku} / {channel} / {locale}')
                target[key] = value
    return list(products.values())


def partial_analysis(path):
    """Return only a diagnostic for an explicitly partial API export, never production records."""
    payload=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(payload,dict) or not isinstance(payload.get('data'),list):
        raise ValueError('Partial analysis requires a local API data array')
    data=payload['data']
    return dict(schema="product-data/partial-analysis", partial=True, row_count=len(data),
                identifiers=[str(row.get("sku","")) if isinstance(row,dict) else "" for row in data],
                pagination={key:payload[key] for key in ("meta","current_page","last_page","total","next_page_url","links")
                            if key in payload})


def _all_pages(payload, count):
    meta = mapping(payload.get('meta'), 'meta')
    stats = {}
    for source in (payload, meta):
        links = source.get('links')
        if isinstance(links,list):
            # A one-page pagination bar can include inactive previous/next placeholders.
            # Reject a navigable URL for any page other than the current one.
            active=0
            for link in links:
                if not isinstance(link,dict) or type(link.get('active',False)) is not bool:
                    raise ValueError('Invalid pagination links array')
                if any(link.get(k) not in (None,'') for k in ('prev','next','prev_page_url','next_page_url')):
                    raise ValueError('Incomplete export. Supply all pages together.')
                if link.get('active') is True:
                    active+=1
                elif any(link.get(k) not in (None,'') for k in ('url','href')):
                    raise ValueError('Incomplete export. Supply all pages together.')
            if active>1:
                raise ValueError('Conflicting active page links')
            links={}
        else:
            links=mapping(links,'links')
        if any(v not in (None,'') for v in (links.get('next'), links.get('prev'), source.get('next_page_url'),
                                             source.get('prev_page_url'))):
            raise ValueError('Incomplete export. Supply all pages together.')
        for name in ('current_page','last_page','total'):
            if name not in source:
                continue
            raw = source[name]
            if type(raw) not in (int,str) or not re.fullmatch(r'[0-9]+',str(raw).strip()):
                raise ValueError(f'Invalid pagination field {name}')
            number = int(raw)
            if (name!='total' and number<1) or number!=stats.setdefault(name, number):
                raise ValueError(f'Conflicting pagination field {name}')
    if stats.get('total', count) != count:
        raise ValueError('Incomplete export. Total does not match product count.')
    if stats.get('current_page', 1) > 1 or stats.get('last_page', 1) > 1:
        if not (payload.get('pages_merged') is True and stats.get('total')==count
                and stats.get('current_page',1)<=stats.get('last_page',1)):
            raise ValueError('Incomplete export. Supply all pages together.')


def load_products(path, media_fields=None, *, path_map=None):
    """Load local products. Frozen product-data/v1 uses its own asset order, never source media fields."""
    source = Path(path).resolve()
    media_fields = MEDIA_FIELDS if media_fields is None else media_fields
    frozen = False
    if path_map is not None and (not isinstance(path_map,dict) or not all(map(visible_text,path_map.values()))):
        raise ValueError('path_map requires an object of explicit old to new filenames')
    if source.suffix.lower() == '.csv':
        records = csv_products(source, media_fields)
    else:
        payload = json.loads(source.read_text('utf-8-sig'))
        if isinstance(payload, dict) and 'sku' not in payload:
            if 'schema' in payload and payload['schema'] != 'product-data/v1':
                raise ValueError('Unsupported product-data schema')
            if 'products' in payload and 'data' in payload:
                raise ValueError('Ambiguous products and data arrays')
            frozen = payload.get('schema') == 'product-data/v1'
            records = payload.get('products', payload.get('data'))
            if not isinstance(records,list):
                raise ValueError('A product collection requires a products or data array')
            _all_pages(payload, len(records))
        else:
            records = payload if isinstance(payload, list) else [payload]
    def is_snapshot(record):
        if frozen:
            return True
        # Older bare normalized rows can be identified by generated provenance.
        # Empty API fields alone say nothing about whether import has taken place.
        if not isinstance(record,dict) or not all(k in record for k in
                ('assets','localized','channels','evidence','warnings','configurable_attributes','variant_structure')):
            return False
        assets = record['assets'] if isinstance(record['assets'],list) else []
        sources = record['evidence'] if isinstance(record['evidence'],list) else []
        return (any(isinstance(a,dict) and (
                    ('content_id' in a and 'asset_id' in a) or
                    ('source_field' in a and 'status' in a))
                    for a in assets) or
                any(isinstance(e,dict) and 'source_pointer' in e and 'source_sha256' in e
                    for e in sources))
    products = [normalize(r, source, f'products/{i}', media_fields, frozen=is_snapshot(r),
                          path_map=path_map) for i,r in enumerate(records)]
    if len({p['sku'] for p in products}) != len(products):
        raise ValueError('Duplicate SKU records. Consolidate their scopes before importing.')
    return products


def select_product(product, channel, locale, market=None):
    """Resolve exactly the requested channel/locale. Return every chosen field's scope."""
    locale = locale_code(locale)
    fields, field_sources = {}, {}
    for scope, values, selected_channel, selected_locale in scopes(product):
        if selected_channel is not None and selected_channel != channel:
            continue
        if selected_locale is not None and selected_locale != locale:
            continue
        if 'sku' in values and values['sku'] != product['sku']:
            raise ValueError(f'{scope}/sku differs from product sku')
        fields.update(values)
        field_sources.update({key: scope for key in values})
    region = market or (locale.split('-')[-1] if '-' in locale else None)
    assets = [a for a in product['assets'] if a.get('channel') in (None, channel)
              and a.get('locale') in (None, locale) and a.get('market') in (None, region)]
    return dict(sku=product['sku'], category=product['category'], fields=fields,
                field_sources=field_sources, assets=assets, warnings=product['warnings'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--partial-analysis', action='store_true',
                        help='List SKU identifiers and pagination only. Output is not a production input.')
    parser.add_argument('--media-fields', type=Path, help='JSON attribute-code to image-role mapping')
    parser.add_argument('--path-map', type=Path, help='JSON mapping from saved asset ID or filename to a verified relocated copy')
    args = parser.parse_args()
    fields = json.loads(args.media_fields.read_text('utf-8-sig')) if args.media_fields else None
    paths = json.loads(args.path_map.read_text('utf-8-sig')) if args.path_map else None
    if args.partial_analysis:
        result = partial_analysis(args.input)
    else:
        result = {'schema': 'product-data/v1', 'products': load_products(args.input, fields, path_map=paths)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf8', dir=args.out.parent, delete=False) as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        name = stream.name
    os.replace(name, args.out)
    if args.partial_analysis:
        print(f"Partial analysis only, {result['row_count']} rows in {args.out}")
    else:
        print(f"{len(result['products'])} products imported to {args.out}")


if __name__ == '__main__':
    try:
        main()
    except (ValueError,OSError,csv.Error) as error:
        raise SystemExit(str(error))
