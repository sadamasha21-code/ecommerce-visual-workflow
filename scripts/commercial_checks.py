"""Read offer amounts conservatively. No currency conversion or inferred eligibility."""
from decimal import Decimal, InvalidOperation
import re
import unicodedata


def norm(s):
    return ' '.join(unicodedata.normalize('NFKC',s).casefold().split())


_CURRENCY=r'(?:us\$|sg\$|s\$|usd|gbp|eur|cny|rmb|rub|sgd|美元|人民币|英镑|欧元|卢布|元|руб(?:лей)?\.?|[$£€¥₽])'
_NUMBER=r"(?:\d{1,3}(?: \d{3})+(?!\d)|\d+)(?:[.,]\d+)*"
_MONEY=re.compile(rf'({_CURRENCY})\s*({_NUMBER})(?!\d|[.,]\d)|(?<![\d.,])({_NUMBER})\s*({_CURRENCY})(?![a-z])')
_SYMBOLS={'us$':'usd','sg$':'sgd','s$':'sgd','£':'gbp','€':'eur','¥':'cny','rmb':'cny','元':'cny',
          '人民币':'cny','美元':'usd','英镑':'gbp','欧元':'eur','卢布':'rub','₽':'rub'}
_RANGE=re.compile(rf'(?:{_CURRENCY}\s*{_NUMBER}\s*[-–—~至]\s*(?:{_CURRENCY}\s*)?{_NUMBER}|{_NUMBER}\s*[-–—~至]\s*{_NUMBER}\s*{_CURRENCY})')
_END=re.compile(r'\b(?:no promotions?|not approved|expired|cancelled|canceled|void|inactive|not valid|no longer valid)\b|未批准|不参加|无促销|已过期|已取消|已失效|活动结束|abgelaufen|отменен')
_OPEN=re.compile(r'\b(?:non[ -]?members?|all customers|open to everyone|available to everyone|no membership(?: required)?|without membership|free for everyone|everyone qualifies)\b|非会员|无需会员|不限会员|所有人可享|人人可享|无需入会')
_MEMBERS=re.compile(r'\b(?:members?|membership|mitglieder)\b|会员|членам')
_EXCLUSION=re.compile(r'non[ -]?members? (?:cannot|are not eligible)|非会员(?:不可|不能|不享受|无权)')
_DISCOUNT=re.compile(r'(?:\d+(?:[.,]\d+)?\s*%\s*(?:off|discount|rabatt|sparen)|'
          r'(?:скидка|скидки|优惠|立减|节省|折扣|save|rabatt)\s*(?:до\s*)?\d+(?:[.,]\d+)?\s*%|'
          r'\d+(?:\.\d+)?折|半价|买[一二三四五\d]+送[一二三四五\d]+|满\s*\d+(?:\.\d+)?\s*减\s*\d+(?:\.\d+)?|'
          r'free for everyone|free shipping|免邮|包邮|kostenloser versand|бесплатная доставка)')
_NEGATIVE=re.compile(r'(?:\bno\b|\bnot\b|\bwithout\b|不含|不支持|不享受|不|无|非|kein(?:e|en)?|нет)\s*(?=free shipping|免邮|包邮|赠品|free gift|kostenloser versand|бесплатная доставка|\d+\s*%|优惠|折扣)')
def discounts(s):
    return {re.sub(r'\s+','',m[0]) for m in _DISCOUNT.finditer(s)}

_GIFT=re.compile(r'\b(?:free gift|free of charge|complimentary gift)\b|免费赠送|赠品')


def _amount(raw,locale):
    if ' ' in raw:
        if not re.fullmatch(r'\d{1,3}(?: \d{3})+(?:[.,]\d{1,2})?',raw):
            raise ValueError('分组价格格式不明确。')
        raw=raw.replace(' ','')
    decimal=',' if (locale or '').lower().startswith(('de','ru')) else '.'
    sep='.' if decimal==',' else ','
    pattern=rf'(?:[0-9]+|[0-9]{{1,3}}(?:{re.escape(sep)}[0-9]{{3}})+)(?:{re.escape(decimal)}[0-9]{{1,2}})?'
    if not re.fullmatch(pattern,raw):
        raise ValueError('价格数字存在地区格式歧义，请核实币种及小数位。')
    try:
        return Decimal(raw.replace(sep,'').replace(decimal,'.'))
    except InvalidOperation as exc:
        raise ValueError('价格格式不明确。') from exc


def prices(s,locale):
    values=set()
    for hit in _MONEY.finditer(s):
        cur=hit[1] or hit[4]
        if cur.startswith('руб'): cur='rub'
        if cur=='$':
            cur={'US':'usd','SG':'sgd'}.get((locale or '').upper()[-2:],'$')
        values.add((_SYMBOLS.get(cur,cur),_amount(hit[2] or hit[3],locale)))
    return values


def check_offer(text,evidence,*,locale=None,poster=False):
    """Compare all explicit currency tokens to a scoped single-price record."""
    s=norm(text)
    money=prices(s,locale)
    discount=discounts(s)
    member_claim=bool(_OPEN.search(s) or re.search(r'members? only|members? (?:pay|price)|会员价|会员专享|仅会员',s))
    if not (poster or money or discount or member_claim or _GIFT.search(s)):
        return
    terms=[v for v in evidence.values() if v.get('topic')=='promotion_terms' and v.get('status') in ('confirmed','supported')]
    if len(terms)!=1:
        raise ValueError('价格、会员或优惠文案须有唯一适用的 promotion_terms 活动依据。')
    row=terms[0]
    basis=norm(row.get('value',row.get('fact','')))
    if not _EXCLUSION.search(basis) and _OPEN.search(basis) and _MEMBERS.search(_OPEN.sub('',basis)):
        raise ValueError('活动依据含多个人群，请拆分核实。')
    if _END.search(basis) or _END.search(s):
        raise ValueError('活动已取消、过期或未批准。')
    if money or poster:
        original=prices(basis,row.get('locale') or locale)
        if len(original)!=1 or len(money)!=1 or original!=money or _RANGE.search(basis) or _RANGE.search(s):
            raise ValueError('文案价格或币种与活动依据不一致。请按目标提供单一生效价，区间及多档价需拆分核对。')
    if (not discount<=discounts(basis) or (_GIFT.search(s) and not _GIFT.search(basis))
            or ((discount or _GIFT.search(s)) and (_NEGATIVE.search(basis) or _NEGATIVE.search(s)))):
        raise ValueError('优惠、赠品或免邮条件缺少对应依据。')
    def audience(v):
        v=_EXCLUSION.sub('',v)
        if _OPEN.search(v):return 'open'
        if _MEMBERS.search(v):return 'member'
        return ''
    source=audience(basis)
    claim=audience(s)
    if (claim and claim!=source) or ((money or poster) and source!=claim):
        raise ValueError('价格适用人群与活动依据不同，请核对会员条件。')


def check_poster(lines,row,locale):
    price=norm(lines[2])
    if not _MONEY.fullmatch(price):
        raise ValueError('price_info 须填写带币种的单一价格。')
    check_offer(' '.join(lines),{'promotion_terms':row},locale=locale,poster=True)
