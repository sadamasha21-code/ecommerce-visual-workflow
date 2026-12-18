"""Offline evidence and final-copy checks shared by plans, reviews and detail pages."""
from decimal import Decimal, Inexact, localcontext
from copy import deepcopy
import re
import unicodedata


def _fold(value):
    # Do not alter what is displayed or what the reviewer signs.
    return ''.join(c for c in unicodedata.normalize("NFKC", value)
                   if unicodedata.category(c) not in {"Cf", "Cs"} and
                   (unicodedata.category(c) != "Cc" or c.isspace()))


def visible_text(value):
    return isinstance(value, str) and any(
        unicodedata.category(c)[0] not in "ZCM" and c != "\u2800" for c in _fold(value))


def scope_evidence(evidence, channel, locale, market):
    """Select the same scoped records for copy, prompts and downstream pages."""
    if not isinstance(evidence, dict):
        raise ValueError("evidence 必须为以证据编号索引的对象")
    def norm(value, name):
        if value is None:
            return None
        if not visible_text(value):
            raise ValueError(f"证据范围 {name} 必须是有效的单个标识")
        result = value.strip().casefold()
        return result.replace("_", "-") if name=="locale" else result
    target = {"channel":norm(channel,"channel"), "locale":norm(locale,"locale"),
              "market":norm(market,"market")}
    if target["market"] is None and target["locale"] and "-" in target["locale"]:
        target["market"]=target["locale"].split("-")[-1]
    result={}
    for key, item in evidence.items():
        if not visible_text(key) or not isinstance(item,dict):
            raise ValueError("证据 ID 和内容不能为空。")
        scope={k:norm(item.get(k),k) for k in target}
        if all(value is None or value==target[k] for k,value in scope.items()):
            result[key]=deepcopy(item)
    return result


HARD = {
    "待补/待确认/待核": r"待(?:填|补证?|确认|定|核实?|核验|提供)",
    "未提供类括注": r"\([^()\n]*(?:未提供|未给出|缺失|待提供)[^()\n]*\)",
    "TODO/TBD": r"(?<![a-z0-9])(?:TODO|TBD|FIXME|lorem\s+ipsum)(?![a-z0-9])",
    "空占位": r"【\s*】|\[\s*\]|(?<![a-z0-9])X{3,}(?![a-z0-9])|\?{3,}",
    "未填写变量": r"\{\{[^{}]*\}\}|\[\s*insert(?=\W)[^\]]*\]",
}
SOFT = {
    "内部建议口吻": r"(?:^|[，。；,;\s])(?:建议|备注|注意):",
    "此处填写": r"此处(?:填|放|写|补)",
    "暂定/拟定": r"暂(?:定|无|不|未)|拟(?:定|用|补)",
    "含括注，请人工确认不是内部说明": r"\([^()\n]{1,40}\)",
}


def scan_copy(text):
    normalized = _fold(text)
    return {level: [label for label, rule in rules.items() if re.search(rule, normalized, re.I)]
            for level, rules in (("hard", HARD), ("soft", SOFT))}


# Convert exact values to mm, g, mL, V or units. Never infer one dimension from another.
_UNITS = {}


def _register(topic, factor, words):
    for word in words.split():
        _UNITS[word] = (topic, Decimal(factor))


for factor, words in (("1", "mm мм 毫米 公厘 millimeter millimetre миллиметр"),
                      ("10", "cm см 厘米 公分 centimeter centimetre zentimeter сантиметр"),
                      ("1000", "m м 米 公尺 meter metre метр"),
                      ("25.4", 'in inch inches 英寸 дюйм дюйма дюймов zoll "')):
    _register('dimensions', factor, words)
    if factor != '25.4':
        for word in words.split():
            if len(word) >= 4:
                endings = ("а", "ов", "у", "е", "ом", "ы", "ах", "ами", "ам") if word[0] >= "а" else ("s",)
                _register('dimensions', factor, ' '.join(word + suffix for suffix in endings))
LENGTH_UNITS = {k: str(f) for k, (topic, f) in _UNITS.items() if topic == "dimensions"}
_register("weight", "1", "g г грамм грамма граммов 克 gram grams gramm")
_register("weight", "1000", "kg кг 千克 公斤 kilograms kilogram kilogramm")
_register("weight", "0.001", "mg мг 毫克")
_register("weight", "453.59237", "lb lbs pound pounds 磅")
_register("weight", "28.349523125", "oz ounce ounces 盎司")
_register("volume", "1", "ml мл milliliter millilitre milliliters millilitres 毫升")
_register("volume", "1000", "l л 升 liter litre liters litres литр литра литров")
_register("voltage", "1", "v в volt volts вольт 伏 伏特")
_register("duration", "60", "小时 小時 h hr hrs hour hours stunde stunden std ч час часа часов")
_register("duration", "1", "分钟 分鐘 min mins minute minutes minuten мин минута минуты минут")
_PERFORMANCE = {
    "heat_retention":re.compile(r"保温|保溫|保热|保熱|保持温热|热饮|\b(?:warm|hot|hei(?:ß|ss)|heat retention|warmhalten|warmhaltung|wärmespeicherung)\b|тепл[оаыую]|горяч"),
    "insulation":re.compile(r"\b(?:isolierung|isolation|insulation)\b|隔热|隔熱|теплоизоляц"),
    "cold_retention":re.compile(r"保冷|保冰|冷饮|\b(?:cold|cool|kühl|kalt|kühlhalten|kalthaltung|cold retention)\b|холод|прохлад"),
    "battery_life":re.compile(r"续航|電池壽命|电池寿命|\b(?:battery life|battery runtime|akkulaufzeit|laufzeit)\b|автономн|от аккумулятора")
}
_COUNTERS = {}
for kind, names in {
    "item":"件 个 只 枚 pcs pc pieces piece units шт штук штуки stk stück",
    "stick":"支 stick sticks",
    "bottle":"瓶 bottle bottles flasche flaschen бутылка бутылки бутылок",
    "can":"罐 cans tins",
    "box":"盒 box boxes schachtel schachteln коробка коробки коробок",
    "carton":"箱 carton cartons",
    "pack":"包 包装 pack packs packung packungen упаковка упаковки упаковок",
    "set":"套 组 set sets комплект комплекта комплектов",
    "sheet":"片 张 sheet sheets",
    "pair":"对 双 pair pairs paar",
}.items():
    _register("quantity", "1", names)
    _COUNTERS.update({word:kind for word in names.split()})
# Capture the whole token, then validate decimal and grouping marks using its own locale.
NUMBER = r"\d+(?:[.,]\d+| \d{3}(?!\d))*"
_UNIT = r'(?:' + '|'.join(re.escape(u) for u in sorted(_UNITS, key=len, reverse=True)) + r')(?![a-zа-яёäöüß0-9])'
_AMOUNT_UNIT = r"(?:%s)" % "|".join(re.escape(k) for k in sorted(_UNITS,key=len,reverse=True)
                                      if _UNITS[k][0] in ("weight","volume"))
_COUNT_UNIT = r"(?:%s)" % "|".join(re.escape(k) for k in sorted(_COUNTERS,key=len,reverse=True))
_HOUR = "(?:"+"|".join(sorted((u for u in _UNITS if _UNITS[u]==("duration",60)), key=len, reverse=True))+")"
_MINUTE = "(?:"+"|".join(sorted((u for u in _UNITS if _UNITS[u]==("duration",1)), key=len, reverse=True))+")"
_COMPOUND_TIME = re.compile(
    rf"(?<![a-zа-яё\d.,])(\d+)\s*{_HOUR}\s*(?:and\s+|и\s+|und\s+|零)?(\d+)\s*(?:{_MINUTE}|m|分)(?![a-zа-яё\d])")
_FRACTION = re.compile(rf"(?<![a-zа-яё.,\d/⁄])(?:(\d+)[ -])?(\d+)\s*[/⁄]\s*(\d+)(?=\s*({_UNIT}))")
_REVERSE_PACK = re.compile(
    rf"(?<![a-zа-яё\d.,])({NUMBER}\s*{_AMOUNT_UNIT})\s*[×xх*]\s*"
    rf"({NUMBER}(?:\s*{_COUNT_UNIT})?)(?![a-zа-яё\d]|[.,]\d|\s*{_UNIT})",re.I)
# Keep shared-unit ranges and ordered dimension tuples intact. Permit explicit units at each endpoint.
_SEP = r"(?:[×xх*]|[-~–—−]|至|到|(?<![a-zа-я])(?:to|до|bis)(?![a-zа-я]))"
_U = rf"\s*(?:\(\s*{_UNIT}\s*\)|{_UNIT})"
_CHAIN = re.compile(rf"(?<![a-zа-яё\d.,]){NUMBER}(?:(?:{_U})?\s*{_SEP}\s*{NUMBER})*{_U}", re.I)
_PART = re.compile(rf"(?P<number>{NUMBER})(?:\s*\(?\s*(?P<unit>{_UNIT})\s*\)?)?", re.I)
_AXIS = {
    "length": r"衣长|长度?|length|länge|длин[аыу]",
    "width": r"宽度?|width|breite|ширин[аыу]",
    "height": r"高度?|height|höhe|высот[аыу]",
    "depth": r"深度?|depth|tiefe|глубин[аыу]",
    "diameter": r"直径|diameter|durchmesser|диаметр|[⌀ø]",
    "thickness": r"厚度?|thickness|dicke|толщин[аыу]",
}
_AXIS_RE = re.compile('|'.join(f'(?P<{name}>{pattern})' for name, pattern in _AXIS.items()),re.I)
_AXIS_ABBR = {"l":"length","w":"width","h":"height","d":"depth","b":"width","t":"depth",
              "д":"length","ш":"width","в":"height","г":"depth"}
_AXIS_NAME = "(?:" + "|".join(_AXIS.values()) + "|[" + "".join(_AXIS_ABBR) + "])"
_AXIS_SEQUENCE = rf"{_AXIS_NAME}(?:\s*[×xх*]\s*{_AXIS_NAME})+"
_PACKAGE = re.compile(r"包装|装箱|外箱|包裹|盒长|包装盒|package|packaging|\bbox\b|упаков|verpackung", re.I)
_BODY = re.compile(r"人体|胸围|腰围|身高|body\s|chest|waist|körper|обхват|рост", re.I)
_ROLE = {"包装": "package", "packaging": "package", "商品": "product", "人体": "body"}
_TOPICS = {"measured_dimensions": "dimensions", "size": "dimensions", "packaging_contents": "contents",
           "count": "quantity", "mass": "weight", "net_weight": "weight", "net_volume": "volume"}
_ALLOWED = {"confirmed", "supported"}
_BOUNDARY = re.compile(r"[。;；\n、!?！？/|→]|(?<!\d)[.,]|[.,](?!\d)")
_BASIS = {
    "weight":re.compile(
        r"(?P<load>承重|承载|负重|载重|承受重量|\b(?:load|holds?|supports?|capacity)\b|нагрузк|traglast|belastbar)"
        r"|(?P<mass>净重|毛重|自重|重量|\b(?:net |gross )?weight\b(?!\s*capacity)|вес|gewicht)"),
    "voltage":re.compile(r"(?<![a-z])(?:(?P<ac>ac)|(?P<dc>dc))(?![a-z])")
}
_PACK_LIST = re.compile(
    r"(?:包装清单|随货清单|装箱清单|包装内含|package contents|box contents|in the box|"
    r"lieferumfang|комплектация|в комплекте)\s*[:：]\s*(.*)", re.I | re.S)


def _as_text(text):
    # NFKC alone joins the integer and numerator in strings such as 1½.
    text = re.sub(r"(?<=\d)(?=[¼½¾⅐-⅞])", " ", text)
    return _fold(text.replace('″', '"').replace('”', '"')).replace('′′','"').lower()


def number_text(value, locale):
    """Write a JSON number for the local parser without treating a dot as grouping."""
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("数值必须有限。")
    raw = format(number, "f")
    return raw.replace(".", ",") if str(locale or "").lower().startswith(("de","ru")) else raw


def _number(raw, locale):
    lang = str(locale or "").lower().replace("_","-").split("-")[0]
    decimal,group = { "de":(",", "."), "ru":(",", " ") }.get(lang,(".",","))
    if not lang:
        # Legacy evidence uses ungrouped decimals. A comma with exactly three
        # trailing digits is ambiguous unless the locale was recorded.
        if "," in raw:
            if re.fullmatch(r"[1-9]\d{0,2},\d{3}",raw):
                raise ValueError(f"数值 {raw} 含义不明，请注明来源地区或使用不分组的数字。")
            decimal,group=","," "
        else:
            group=" "
    if " " in raw:
        group=" "
    integer,mark,fraction=raw.partition(decimal)
    if mark and not fraction.isdigit():
        raise ValueError(f"数值 {raw} 与地区小数点或分组格式不符。")
    if not integer.isdigit():
        if not re.fullmatch(r"[1-9]\d{0,2}(?:"+re.escape(group)+r"\d{3})+",integer):
            raise ValueError(f"数值 {raw} 与地区分组格式不符。")
        integer=integer.replace(group,"")
    return Decimal(integer+("."+fraction if fraction else ""))


def _condition_matches(condition, clause):
    if not condition:
        return True
    # Prevent a lexical fragment (folded/unfolded, XL/XL2) or another
    # sentence from lending its qualifier to the current measurement.
    token=_as_text(condition).strip()
    if token in _UNITS:
        # A litre or metre cannot be a size qualifier, even in a nearby measurement.
        clause = _CHAIN.sub(" ", clause)
        sizes = re.findall(r"\bsize\s*[:=]?\s+([a-z0-9]+)\b", clause)
        if any(size != token for size in sizes):
            return False
    edge=r"[a-z0-9а-яёäöüß]"
    match=re.search(r"(?<!"+edge+")"+re.escape(token)+r"(?!"+edge+")",clause)
    if not match or re.search(r"(?:\bnot|\bexcept|\bwithout|未|非|不)\s*$",clause[:match.start()]):
        return False
    if re.match(r"size\s+",token) and any(size!=token for size in re.findall(r"\bsize\s+[a-z0-9]+\b",clause)):
        return False
    return True


def _ordered_axes(text,start,end,count):
    """Preserve the complete dimensional order on either side of a tuple."""
    left = re.search(rf"(?<![a-zа-яё])({_AXIS_SEQUENCE})\s*\)?\s*[:=]?\s*$",text[:start])
    right = re.match(rf"\s*\(?\s*({_AXIS_SEQUENCE})(?![a-zа-яё])",text[end:])
    result = None
    for match in (left,right):
        if not match:
            continue
        order = [(_AXIS_ABBR.get(label) or _AXIS_RE.fullmatch(label).lastgroup)
                 for label in re.split(r"\s*[×xх*]\s*",match[1])]
        if len(order) != count or (result and result != order):
            raise ValueError("多轴尺寸的方向标注与数值不一致。")
        result = order
    return result


_OBJECT_RESET = re.compile(r"\b(?:product|body|item)\b|商品|本体|人体")


def _context(text, start, end, topic):
    # A colon separates a label from its value, not separate objects.
    prefix = text[max(0,start-360):start]
    labels = _BOUNDARY.split(prefix)
    left = labels[-1][-80:]
    right = _BOUNDARY.split(text[end:],maxsplit=1)[0][:48]
    if (len(labels)>1 and prefix.endswith((","+left,"、"+left))
            and not _OBJECT_RESET.search(left)):
        previous=labels[-2].strip()[-80:]
        # Propagate a heading along consecutive comma-separated axes. Never
        # carry it into another object or across an intervening sentence.
        if _AXIS_RE.search(left) and not (_PACKAGE.search(left) or _BODY.search(left)):
            for sep, label in zip(reversed(_BOUNDARY.findall(prefix)),reversed(labels[:-1])):
                if sep not in (",","、"):
                    break
                if _PACKAGE.search(label):
                    left="package "+left
                    break
                if _BODY.search(label):
                    left="body "+left
                    break
                if _OBJECT_RESET.search(label) or not _AXIS_RE.search(label):
                    break
        if re.fullmatch(r"(?:size\s+[a-z0-9]+|folded|unfolded)",previous):
            left=previous+" "+left
    clause = left + text[start:end] + right
    left = left.rstrip(" :：")
    found = list(_AXIS_RE.finditer(left))
    postfix = re.match(r"\s*\(?\s*(long|wide|tall|high|deep|长|宽|高|深)(?![a-z])", right)
    axis = found[-1].lastgroup if found else None
    if postfix and not axis:
        axis = {"long":"length","wide":"width","tall":"height","high":"height","deep":"depth",
                "长":"length","宽":"width","高":"height","深":"depth"}[postfix[1]]
    post_label = re.match(r"\s+(?:in\s+)?("+_AXIS_RE.pattern+r")(?![a-zа-яёäöüß])",right)
    if post_label and not axis:
        axis = _AXIS_RE.fullmatch(post_label[1]).lastgroup
    wrapped = re.match(r"\s*\(\s*([^)]{1,16})\s*\)",right)
    if wrapped and not axis:
        label = _AXIS_RE.fullmatch(wrapped[1])
        if label:
            axis = label.lastgroup
    object_label = left + (" " + wrapped[1] + " " if wrapped else "")
    in_package = bool(_PACKAGE.search(object_label) or _PACK_LIST.search(text[:start]))
    obj = "package" if in_package else "body" if _BODY.search(object_label) else "product"
    # Keep the comparator with the performance it limits, in either order.
    # Match complete negative comparisons before their positive suffixes.
    limit = left
    if topic=="duration":
        for pattern in _PERFORMANCE.values():
            limit=pattern.sub(" ",limit)
        limit=re.sub(r"(?:时长|时间|可|dauer)\s*$", "",limit.strip()).rstrip(" :：")
    if re.search(r"(?:≤|<=|不超过|最多|最长|长达|可达|不大于|不多于|至多|up to|at most|(?:no|not) more than|"
                 r"не более|до|bis(?: zu)?|maximal|maximum|max\.?)\s*$",limit):
        op = "le"
    elif re.search(r"(?:≥|>=|至少|最少|不小于|不少于|不低于|不短于|at least|(?:no|not) (?:less|fewer) than|"
                   r"не менее|от|mindestens|minimum)\s*$",limit):
        op = "ge"
    elif re.search(r"(?:<|少于|小于|less than|fewer than)\s*$",limit):
        op = "lt"
    elif re.search(r"(?:>|超过|大于|more than)\s*$",limit):
        op = "gt"
    elif re.match(r"\s*(?:以上|及以上|or more\b|or longer\b)",right) or (
            topic=="duration" and re.match(r"\s*\+(?!\s*\d)",right)):
        op = "ge"
    elif re.match(r"\s*(?:以下|及以下|or less\b|max(?:imum)?\b)",right):
        op = "le"
    else:
        op = "eq"
    return obj, axis, op, clause


def _compound_minutes(match):
    hours, minutes = map(int, match.groups())
    if minutes>=60:
        raise ValueError("复合时长中的分钟数应小于 60。")
    return f"{hours*60+minutes} min"


def _fraction_value(match, locale):
    # A slash between two voltage ratings or a pack count is ambiguous.
    # Do not let the denominator alone become an authorized measurement.
    if _UNITS[match[4]][0] not in ("dimensions","weight","volume"):
        raise ValueError("请按实际用途分别标明数值及单位。")
    whole, numerator, denominator = int(match[1] or 0),int(match[2]),int(match[3])
    if not denominator or (match[1] and numerator>=denominator):
        raise ValueError("分数尺寸或含量无效。")
    with localcontext() as ctx:
        # Only terminating fractions can be compared exactly in this decimal ledger.
        ctx.traps[Inexact]=True
        ctx.prec=max(ctx.prec,5*len(match[0])+12)
        try:
            return number_text(Decimal(whole)+Decimal(numerator)/denominator,locale)
        except Inexact as exc:
            raise ValueError("分数不能精确换算，请提供同一测量值的已核十进制依据。") from exc


def _value_bases(text,hits):
    """Associate a label once, using the order of prefix or suffix labels in a clause."""
    by_pos={}
    for topic,pattern in _BASIS.items():
        relevant=[h for h,parts in hits if _UNITS[parts[-1]["unit"]][0]==topic]
        if not relevant:
            continue
        groups=[]
        for hit in relevant:
            if not groups or _BOUNDARY.search(text,groups[-1][-1].end(),hit.start()):
                groups.append([])
            groups[-1].append(hit)
        for group in groups:
            before=_BOUNDARY.split(text[max(0,group[0].start()-80):group[0].start()])[-1]
            after=_BOUNDARY.split(text[group[-1].end():group[-1].end()+80],maxsplit=1)[0]
            pieces=[before,*[text[a.end():b.start()] for a,b in zip(group,group[1:])],after]
            labels=[[m.lastgroup for m in pattern.finditer(piece)] for piece in pieces]
            if topic=='voltage' and any(len(set(tags))>1 for tags in labels):
                raise ValueError("同一电压的交直流标注不明确，请将输入和输出分行。")
            # With a terminal label and no leading one, "120VAC 12VDC"
            # is suffix notation. "AC120V DC12V" follows prefix order.
            suffix=not labels[0] and bool(labels[-1])
            for i,hit in enumerate(group):
                tags=labels[i+int(suffix)]
                if i==len(group)-1 and not suffix and labels[-1]:
                    if tags and tags[-1]!=labels[-1][0]:
                        raise ValueError("同一数值前后的用途或电制冲突，请逐项标明。")
                    tags=labels[-1]
                if tags:
                    by_pos[hit.start()]=tags[-1]
    return by_pos


def _measurements(value, field="", *, strict=True, locale=None, performance=None):
    text = _as_text(value)
    text = re.sub(r"(?<![a-z\d])(\d+)[‐‑-]pack\b",r"\1 pcs",text)
    # Preserve idiomatic "2-in-1" while admitting "1/2-inch" and "90-minute".
    text = re.sub(rf"(?<=\d)[‐‑-](?!in[‐‑-]\d)(?={_UNIT})"," ",text)
    if "/" in text or "⁄" in text:
        text = _FRACTION.sub(lambda m:_fraction_value(m,locale),text)
    text = re.sub(r"(?<![a-z])(ac|dc)(?=\d)",r"\1 ",text)
    text = re.sub(r"(?<=\d)\s*v(ac|dc)(?![a-z])",r" v \1",text)
    text = re.sub(rf"(?<![\d.,])({NUMBER})\+\s*(?=(?:{_HOUR}|{_MINUTE})(?![a-zа-яё]))",r"≥\1 ",text)
    text = re.sub(r"(?<=\d)\s*(std|min)\.(?=\s|$)",r" \1",text)
    text = _COMPOUND_TIME.sub(_compound_minutes,text)
    text = _REVERSE_PACK.sub(r"\2 × \1",text)
    # Handle a unit in a table label, e.g. "Length (cm): 20", "电压 [V] 220".
    text = re.sub(rf"(?<!\d)[(\[]\s*({_UNIT})\s*[)\]]\s*[:=]?\s*"
                  rf"({NUMBER}(?:\s*{_SEP}\s*{NUMBER})*)",
                  r" \2 \1", text)
    text = re.sub(r"(length|width|height|depth|voltage|breite|höhe|länge)(?=\d)",r"\1 ",text)
    # Translate pack counts that have an explicit quantity label.
    text = re.sub(rf"(?:pack of|quantity|count|数量|件数|количество|anzahl)\s*[:=]?\s*({NUMBER})(?!\d|[.,]\d|\s*{_UNIT})",
                  r"\1 pcs", text)
    matched = []
    hits=[(h,list(_PART.finditer(h[0]))) for h in _CHAIN.finditer(text)]
    bases=_value_bases(text,hits)
    for hit,parts in hits:
        raw = hit[0]
        unit = parts[-1]["unit"]
        topic = _UNITS[unit][0]
        context = text[max(0,hit.start()-24):hit.start()]
        following = text[hit.end():hit.end()+16]
        # Prevent product/model numbers, optical settings and canvas parameters from becoming measurements.
        if (topic == "dimensions" and unit == "mm" and
            (re.search(r"(?:焦距|\bfocal length|\blens|镜头)\s*[:=]?\s*$",context) or
             (not _AXIS_RE.search(context) and re.match(
                 r"\s*(?:镜头|焦距|lens\b|macro\b|camera lens\b)",following)))):
            continue
        if raw == "3l" and text.strip() == raw and field in ("product_description", "product", "model", "sku"):
            continue
        if unit == "l" and re.fullmatch(r"\d+l", raw) and (
            re.search(r"(?:torrentshell|jacket|куртк\w*|外套|冲锋衣|尺码|型号|model)\s*[:=]?\s*$",context)
            or re.match(r"\s*(?:jacket\b|куртк|外套|冲锋衣)",following)):
            continue
        if unit=="in" and re.match(r"\s+\d+\b",following) and not _AXIS_RE.search(context):
            continue
        if unit in ("в","in") and not _AXIS_RE.search(context) and re.match(r"\s+(?:the|a|an|stock|black|white|one|color|комплекте|наборе|упаковке)\b",following):
            continue
        obj, axis, op, clause = _context(text,hit.start(),hit.end(),topic)
        units = [p["unit"] or unit for p in parts]
        kind = "single"
        if len(parts) > 1:
            separators = [raw[a.end():b.start()] for a,b in zip(parts,parts[1:])]
            kind = "tuple" if all(re.search("[×xх*]", sep) for sep in separators) else "range"
        # A count preceding a volume or mass is dimensionless. Only the
        # second term is converted, unlike the axes of a size diagram.
        if kind=="tuple" and topic in ("weight","volume"):
            if len(parts)!=2 or (parts[0]["unit"] and _UNITS[units[0]][0]!="quantity"):
                raise ValueError(f"{field} 请拆分包装数量与单件净含量 {raw}")
            kind="multipack"
        elif any(_UNITS[u][0] != topic for u in units):
            raise ValueError(f"{field} 混用不同类别的单位，请逐项标注 {raw}")
        with localcontext() as ctx:
            # Preserve every input digit plus the exact conversion factor.
            ctx.prec=max(ctx.prec,max(len(p["number"]) for p in parts)+12)
            values = tuple(_number(p["number"],locale) * (1 if i==0 and kind=="multipack" else _UNITS[u][1])
                           for i,(p,u) in enumerate(zip(parts,units)))
            canonical=[format(v.normalize(),"f") for v in values]
        basis=None
        if kind=="multipack":
            if values[0]<=0 or values[0]!=values[0].to_integral():
                raise ValueError(f"{field} 包装件数必须为正整数。")
            basis=_COUNTERS.get(parts[0]["unit"],"item")
        elif topic=="quantity":
            if len({_COUNTERS[u] for u in units})!=1:
                raise ValueError(f"{field} 计件单位不一致，请分别注明。")
            basis=_COUNTERS[unit]
        elif topic=="weight":
            basis=bases.get(hit.start(),"mass")
        elif topic=="voltage":
            basis=bases.get(hit.start())
        elif topic=="duration":
            # Check measured product performance, not delivery times or arbitrary model numbers.
            if performance is None and (re.search(r"(?:发货|送达|配送|shipping|delivery|dispatch|lieferung|versand|доставка)\s*(?:within|in|innerhalb von|за)?\s*$",context)
                                        or re.match(r"\s*(?:内)?(?:发货|送达|配送|shipping|delivery|dispatch|lieferung|versand|доставка)",following)):
                continue
            types={key for key,pattern in _PERFORMANCE.items() if pattern.search(clause)}
            if performance is not None:
                types.add(performance)
            if not types:
                continue
            if len(types)!=1 or kind=="tuple":
                raise ValueError(f"{field} 请按不同性能分别列明时长和测试条件。")
            basis=next(iter(types))
        if strict and (re.search(r"[-−]\s*$",context) or
                       any(v < 0 or (v == 0 and topic in ("dimensions","quantity","duration")) for v in values) or
                       (topic == "quantity" and any(v != v.to_integral() for v in values)) or
                       (kind == "range" and (len(values)!=2 or values[0] >= values[1]))):
            raise ValueError(f"{field} 的数值或区间无效 {raw}")
        if strict and kind=="range" and re.search(r"[×xх*]",raw):
            raise ValueError(f"{field} 混合区间与多轴尺寸，请拆分表示。")
        matched.append(dict(topic=topic, object=obj, axis=axis if topic=="dimensions" else None,
                            kind=kind, op=op, basis=basis, _clause=clause,
                            values=canonical, text=raw))
        if topic=="dimensions" and kind=="tuple":
            axes=_ordered_axes(text,hit.start(),hit.end(),len(parts))
            if axes:
                matched[-1].update(axes=axes,axis=None)
    if strict:
        # Reject recognizable length syntax that failed to parse, rather than ignoring part of a claim.
        stripped = _CHAIN.sub(" [measured] ",text)
        if re.search(r"(?:衣长|长度|宽度|高度|厚度|直径|电压|净含量|length|width|height|voltage|net weight|"
                     r"длина|ширина|высота|breite|höhe|länge)\s*[:=]\s*\d",stripped):
            raise ValueError(f"{field} 有规格值缺单位，请核对原始资料。")
        if re.search(r"\d\s*(?:[（(]\s*)?(?:cm|mm|厘米|毫米|英寸|см|мм|inch(?:es)?|дюйм|zoll|[\"′])",stripped):
            raise ValueError(f"{field} 包含未能解析的尺寸，请核对数值及单位。")
    return matched


def length_values(text):
    """Legacy set of millimetres for display only. Never use set containment for approval."""
    return {Decimal(n) for c in _measurements(text, strict=False)
            if c["topic"]=="dimensions" for n in c["values"]}


def validate_evidence(evidence, sku=None):
    """Validate an explicit request ledger and bind legacy source/value entries to the chosen SKU."""
    if not isinstance(evidence,dict):
        raise ValueError("evidence 须为按证据 ID 索引的对象。")
    normalized = {}
    for key,item in evidence.items():
        if not visible_text(key) or not isinstance(item,dict):
            raise ValueError("证据 ID 和内容不能为空。")
        source=item.get("source")
        value=item.get("value",item.get("fact"))
        if not visible_text(source) or scan_copy(source)["hard"]:
            raise ValueError(f"证据 {key} 需要可读来源 source。")
        if type(value) in (int,float):
            value=number_text(value,item.get("locale"))
        if not visible_text(value) or scan_copy(value)["hard"]:
            raise ValueError(f"证据 {key} 需要可读事实 value。")
        if sku is not None and item.get("sku",sku)!=sku:
            raise ValueError(f"证据 {key}.sku 与目标 {sku} 不符。")
        status=item.get("status","supported")
        if not isinstance(status,str) or status not in _ALLOWED:
            raise ValueError(f"证据 {key} 尚未确认或不支持本款宣称。")
        if item.get("id",key)!=key:
            raise ValueError(f"证据 {key} 编号与记录不符。")
        topic=item.get("topic",_TOPICS.get(key,key))
        if not visible_text(topic):
            raise ValueError(f"证据 {key}.topic 无效。")
        topic=_TOPICS.get(topic,topic)
        performance=item.get("performance")
        if topic in _PERFORMANCE:
            if performance is not None and performance!=topic:
                raise ValueError(f"证据 {key} 性能类别冲突。")
            performance=topic
            topic="duration"
        elif topic=="performance_duration":
            topic="duration"
        if performance is not None and topic=="duration":
            if not visible_text(performance) or performance not in _PERFORMANCE:
                raise ValueError(f"证据 {key} 缺少可识别的性能类别。")
            item=dict(item,performance=performance)
        if key=="measured_dimensions" and topic!="dimensions":
            raise ValueError("measured_dimensions 需要尺寸主题。")
        if "unit" in item:
            if not visible_text(item["unit"]):
                raise ValueError(f"证据 {key}.unit 无效。")
            if re.fullmatch(NUMBER,value):
                value+=" "+item["unit"]
        if "fact" in item and "value" in item:
            alias=item["fact"]
            if not visible_text(alias) or _fold(alias).strip()!=_fold(value).strip():
                raise ValueError(f"证据 {key} 的 fact 与 value 冲突，请保留同一条已核事实。")
        if topic in {"dimensions","weight","voltage","volume","quantity","net_content","duration"}:
            rows = _measurements(value, f"证据 {key}", locale=item.get("locale"),
                                 performance=performance if topic=="duration" else None)
            kinds = {"weight","volume"} if topic=="net_content" else {topic}
            if not any(c["topic"] in kinds for c in rows):
                raise ValueError(f"证据 {key} 缺可识别的实测数值与单位。")
        for tag in ("condition","object","axis","locale","channel","market"):
            if tag in item and not visible_text(item[tag]) and not (
                    tag in ("locale","channel","market") and item[tag] is None):
                raise ValueError(f"证据 {key}.{tag} 不能为空。")
        normalized[key]=dict(item,id=key,sku=item.get("sku",sku),topic=topic,source=source,
                             status=status,value=value)
        if "fact" in item:
            normalized[key]["fact"]=value
    return normalized


def _authorized(evidence, sku):
    for key,item in evidence.items():
        if not isinstance(item,dict):
            raise ValueError(f"证据 {key} 缺可读事实。")
        if item.get("status") in ("visible","pending","unknown","forbidden"):
            continue
        record = validate_evidence({key:item},sku)[key]
        topic=record["topic"]
        for row in _measurements(record["value"],f"证据 {key}",locale=record.get("locale"),
                                performance=record.get("performance") if topic=="duration" else None):
            if row["topic"] != topic and not (
                (topic in ("contents","package_or_variant_manifest") and row["topic"]=="quantity") or
                (topic=="net_content" and row["topic"] in ("weight","volume"))):
                continue
            for prop in ("axis","object"):
                explicit = record.get(prop)
                if explicit is not None:
                    if not visible_text(explicit):
                        raise ValueError(f"证据 {key}.{prop} 无效。")
                    explicit=_ROLE.get(explicit,explicit)
                    if row[prop] not in (None,"product",explicit):
                        raise ValueError(f"证据 {key}.{prop} 自相矛盾。")
                    row[prop]=explicit
            row["condition"] = record.get("condition")
            yield key,row


def _items(text):
    # A declared list owns the rest of its field. Decimal marks, model periods
    # and wrapped list items must not truncate the part being checked.
    pieces=re.split(r"\s*(?:、|(?<!\d),|,(?!\d)|[+;\n]|与|和|\band\b|\bund\b|\bи\b)\s*",
                    _as_text(text).rstrip(" .。!?"))
    result=sorted(x.strip() for x in pieces if x.strip())
    if not result:
        raise ValueError("包装清单缺少可核对的条目。")
    return result


def check_claims(text, evidence, sku=None, *, field="文案", locale=None):
    """Return exact, source-linked facts. Raise on unsupported measurable claims."""
    if not isinstance(text,str):
        raise ValueError(f"{field} 必须为字符串。")
    found=_measurements(text,field,locale=locale)
    packs = list(_PACK_LIST.finditer(text))
    if not found and not packs:
        return []
    if not isinstance(evidence,dict):
        raise ValueError(f"{field} 缺证据账本。")
    approved=list(_authorized(evidence,sku))
    for row in found:
        clause=row.pop("_clause")
        references=[k for k,e in approved if all(e[x]==row[x] for x in ("topic","kind","values","op","object","basis"))
                    and (not row["axis"] or row["axis"]==e["axis"])
                    and (not row.get("axes") or row["axes"]==e.get("axes"))
                    and _condition_matches(e["condition"],clause)]
        if not references:
            raise ValueError(f"{field} 的 {row['text']} 缺本 SKU 同对象、方向及单位等值证据。")
        row["evidence_ids"]=references
    for pack in packs:
        refs = []
        for key,item in evidence.items():
            if item.get("status") in ("visible","pending","unknown","forbidden"):
                continue
            record=validate_evidence({key:item},sku)[key]
            if record["topic"] not in ("contents","package_or_variant_manifest"):
                continue
            value=record["value"]
            declared=_PACK_LIST.search(value)
            if (_condition_matches(record.get("condition"),_as_text(pack[0]))
                    and _items(declared[1] if declared else value) == _items(pack[1])):
                refs.append(key)
        if not refs:
            raise ValueError(f"{field} 的包装清单与本款资料不匹配。")
        found.append(dict(topic="contents",items=_items(pack[1]),evidence_ids=refs))
    return found
