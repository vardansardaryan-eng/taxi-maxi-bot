"""Աշխարհագրություն՝ հեռավորություն, քաղաքներ, Google Maps (Geocoding + Routes), կոորդինատներ հղումներից։"""
from __future__ import annotations

import logging
import math
import re
from urllib.parse import unquote

log = logging.getLogger("taximaxi.geo")

AM_BOX = {"s": 38.83, "w": 43.44, "n": 41.31, "e": 46.63}
# Google-ի «կոպիտ» արդյունքներ՝ միայն քաղաք/թաղամաս, առանց փողոցի
COARSE_TYPES = {"locality", "political", "sublocality", "sublocality_level_1", "sublocality_level_2",
                "administrative_area_level_2", "administrative_area_level_3", "colloquial_area", "postal_code",
                "neighborhood", "postal_town"}


def in_armenia(lat: float, lng: float) -> bool:
    return AM_BOX["s"] <= lat <= AM_BOX["n"] and AM_BOX["w"] <= lng <= AM_BOX["e"]


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# Հայաստանի քաղաքներ (հայերեն, լատինատառ, ռուսերեն)։ «Աբովյան»-ը չկա՝ այն նաև փողոցի անուն է։
_CITIES = (
    "Երևան Yerevan Ереван|Գյումրի Gyumri Гюмри|Վանաձոր Vanadzor Ванадзор|Վաղարշապատ Vagharshapat Вагаршапат|"
    "Էջմիածին Ejmiatsin Etchmiadzin Эчмиадзин|Հրազդան Hrazdan Раздан|Կապան Kapan Капан|Արմավիր Armavir Армавир|"
    "Արտաշատ Artashat Арташат|Իջևան Ijevan Иджеван|Գավառ Gavar Гавар|Գորիս Goris Горис|Չարենցավան Charentsavan Чаренцаван|"
    "Մասիս Masis Масис|Աշտարակ Ashtarak Аштарак|Սևան Sevan Севан|Դիլիջան Dilijan Дилижан|Սպիտակ Spitak Спитак|"
    "Ալավերդի Alaverdi Алаверди|Ստեփանավան Stepanavan Степанаван|Եղվարդ Yeghvard Егвард|Վեդի Vedi Веди|Արթիկ Artik Артик|"
    "Սիսիան Sisian Сисиан|Ծաղկաձոր Tsaghkadzor Цахкадзор|Ջերմուկ Jermuk Джермук|Մեղրի Meghri Мегри|"
    "Եղեգնաձոր Yeghegnadzor Ехегнадзор|Թալին Talin Талин|Բյուրեղավան Byureghavan Бюрегаван|Քաջարան Kajaran Каджаран|"
    "Ապարան Aparan Апаран|Բերդ Berd Берд|Նոյեմբերյան Noyemberyan Ноемберян|Վարդենիս Vardenis Варденис|"
    "Ճամբարակ Chambarak Чамбарак|Մեծամոր Metsamor Мецамор|Վայք Vayk Вайк|Տաշիր Tashir Ташир|Ագարակ Agarak Агарак|"
    "Մարտունի Martuni Мартуни|Արարատ Ararat Арарат"
)
AM_CITIES = [g.split(" ") for g in _CITIES.split("|")]
COUNTRY = {"hy": "Հայաստան", "ru": "Армения", "en": "Armenia"}


# Քաղաքների կենտրոնների մոտավոր կոորդինատներ՝ ուղևորի քաղաքը որոշելու համար առանց Google-ի հարցման
CITY_CENTERS = {
    "Երևան": (40.1792, 44.4991), "Գյումրի": (40.7894, 43.8475), "Վանաձոր": (40.8128, 44.4883),
    "Վաղարշապատ": (40.1650, 44.2936), "Հրազդան": (40.4970, 44.7660), "Կապան": (39.2076, 46.4058),
    "Արմավիր": (40.1546, 44.0383), "Արտաշատ": (39.9539, 44.5506), "Իջևան": (40.8756, 45.1492),
    "Գավառ": (40.3589, 45.1267), "Գորիս": (39.5111, 46.3386), "Չարենցավան": (40.4019, 44.6417),
    "Մասիս": (40.0675, 44.4353), "Աշտարակ": (40.2991, 44.3622), "Սևան": (40.5486, 44.9486),
    "Դիլիջան": (40.7408, 44.8636), "Սպիտակ": (40.8322, 44.2672), "Ալավերդի": (41.0975, 44.6714),
    "Ստեփանավան": (41.0089, 44.3867), "Սիսիան": (39.5208, 46.0322), "Ծաղկաձոր": (40.5328, 44.7206),
    "Ջերմուկ": (39.8417, 45.6722), "Մեղրի": (38.9022, 46.2447), "Եղեգնաձոր": (39.7611, 45.3333),
    "Արթիկ": (40.6172, 43.9758), "Թալին": (40.3911, 43.8697), "Արարատ": (39.8306, 44.7006),
    "Վեդի": (39.9106, 44.7278), "Մարտունի": (40.1400, 45.3064), "Վարդենիս": (40.1814, 45.7300),
    "Բերդ": (40.8806, 45.3906), "Նոյեմբերյան": (41.1736, 44.9981), "Բյուրեղավան": (40.3140, 44.5930),
    "Եղվարդ": (40.3214, 44.4814), "Մեծամոր": (40.1450, 44.1170), "Ճամբարակ": (40.5931, 45.3483),
    "Տաշիր": (41.1206, 44.2856), "Ապարան": (40.5933, 44.3589), "Քաջարան": (39.1511, 46.1597),
    "Վայք": (39.6889, 45.4664),
}


def nearest_city(lat: float, lng: float, max_km: float = 40) -> str:
    """Մոտակա քաղաքը (հայերեն անունով) կամ '', եթե max_km-ի սահմաններում քաղաք չկա։"""
    best, best_km = "", max_km
    for name, (clat, clng) in CITY_CENTERS.items():
        km = haversine_km(lat, lng, clat, clng)
        if km < best_km:
            best, best_km = name, km
    return best


def city_in(addr: str) -> str:
    """Հասցեում նշված քաղաքը (հայերեն անունով) կամ ''։"""
    tokens = re.split(r"[\s,.;()]+", str(addr or "").lower())
    text = " " + " ".join(tokens) + " "
    for names in AM_CITIES:
        if any(f" {n.lower()} " in text for n in names):
            return names[0]
    return ""


def with_city(addr: str, city: str = "", default_city: str = "Երևան") -> str:
    addr = str(addr or "")
    country = "" if re.search(r"Հայաստան|Armenia|Армения", addr, re.I) else ", Հայաստան"
    if city_in(addr):
        return addr + country
    return f"{addr}, {city or default_city}{country}"


def short_addr(s: str) -> str:
    """«Աբովյան փողոց 10, Երևան 0010, Հայաստան» → «Աբովյան փողոց 10, Երևան»"""
    parts = []
    for x in str(s or "").split(","):
        x = re.sub(r"\s+\d{4}$", "", x.strip())
        if not x or re.fullmatch(r"\d{4}", x) or re.fullmatch(r"(Հայաստան|Armenia|Армения)", x, re.I):
            continue
        parts.append(x)
    return ", ".join(parts)[:60]


def norm_name(s: str) -> str:
    s = str(s or "").lower().replace("և", "եւ").replace("ё", "е")
    s = re.sub(r"[«»\"'`.,;:()\[\]\-–—_/\\!?№#]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


_COORD_RE = re.compile(r"^(-?\d{1,2}\.\d+)\s*[, ]\s*(-?\d{1,3}\.\d+)$")
_URL_PATS = [
    re.compile(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)"),
    re.compile(r"[?&](?:q|query|ll|destination|center)=(-?\d+\.\d+),\s*(-?\d+\.\d+)"),
    re.compile(r"@(-?\d+\.\d+),(-?\d+\.\d+)"),
    re.compile(r"/search/(-?\d+\.\d+),\s*\+?(-?\d+\.\d+)"),
]


def coords_from_text(t: str) -> tuple[float, float] | None:
    m = _COORD_RE.match(str(t or "").strip())
    return (float(m.group(1)), float(m.group(2))) if m else None


def coords_from_url(url: str) -> tuple[float, float] | None:
    url = unquote(url)
    for p in _URL_PATS:
        m = p.search(url)
        if m:
            return float(m.group(1)), float(m.group(2))
    return None


def is_maps_link(t: str) -> bool:
    t = str(t or "").strip()
    return bool(re.fullmatch(r"https?://\S+", t, re.I) and re.search(r"google|goo\.gl", t, re.I))


class Maps:
    """Google Maps Platform՝ Geocoding API և Routes API։ Առանց key-ի՝ միայն մոտավոր հաշվարկ։"""

    def __init__(self, key: str, http=None):
        self.key = key
        self.http = http           # httpx.AsyncClient
        self._cache: dict = {}

    @property
    def enabled(self) -> bool:
        return bool(self.key and self.http)

    async def _get_json(self, url: str, params: dict) -> dict:
        try:
            r = await self.http.get(url, params=params)
            return r.json()
        except Exception as e:
            log.warning("Maps GET error: %s", e)
            return {}

    async def geocode_raw(self, query: str, lang: str = "hy") -> list[dict]:
        if not self.enabled:
            return []
        key = ("g", query, lang)
        if key in self._cache:
            return self._cache[key]
        b = AM_BOX
        data = await self._get_json("https://maps.googleapis.com/maps/api/geocode/json", {
            "address": query, "region": "am", "language": lang, "key": self.key,
            "bounds": f"{b['s']},{b['w']}|{b['n']},{b['e']}",
        })
        if data.get("status") not in ("OK", "ZERO_RESULTS"):
            log.warning("Geocoding status %s: %s", data.get("status"), data.get("error_message"))
        res = data.get("results") or []
        if len(self._cache) > 2000:
            self._cache.clear()
        self._cache[key] = res
        return res

    async def reverse(self, lat: float, lng: float, lang: str = "hy") -> dict | None:
        if not self.enabled:
            return None
        key = ("r", round(lat, 5), round(lng, 5), lang)
        if key in self._cache:
            return self._cache[key]
        data = await self._get_json("https://maps.googleapis.com/maps/api/geocode/json",
                                    {"latlng": f"{lat},{lng}", "language": lang, "key": self.key})
        res = (data.get("results") or [None])[0]
        self._cache[key] = res
        return res

    async def reverse_label(self, lat: float, lng: float, lang: str = "hy") -> str | None:
        r = await self.reverse(lat, lng, lang)
        return short_addr(r["formatted_address"]) if r else None

    async def city_at(self, lat: float, lng: float) -> str:
        city = nearest_city(lat, lng)            # անվճար՝ առանց Google-ի հարցման
        if city:
            return city
        r = await self.reverse(lat, lng, "hy")
        for c in (r or {}).get("address_components", []):
            if "locality" in c.get("types", []):
                return c.get("long_name", "")
        return ""

    async def geocode(self, query: str) -> tuple[float, float] | None:
        res = await self.geocode_raw(query)
        for x in res:
            loc = x["geometry"]["location"]
            if in_armenia(loc["lat"], loc["lng"]):
                return loc["lat"], loc["lng"]
        return None

    async def find_places(self, q: str, ctx: dict, default_city: str, lang: str = "hy") -> list[dict]:
        """Մինչև 5 տարբերակ Հայաստանում՝ նախ ուղևորի քաղաքում։"""
        if not self.enabled:
            return []
        queries = []
        for x in (with_city(q, ctx.get("city", ""), default_city), q + ", Հայաստան", q):
            if x not in queries:
                queries.append(x)
        seen, out = set(), []
        for query in queries:
            if out:          # արդեն գտել ենք՝ մյուս տարբերակները չենք փորձում (խնայում ենք հարցումները)
                break
            for x in await self.geocode_raw(query, lang):
                loc = (x.get("geometry") or {}).get("location")
                if not loc or not in_armenia(loc["lat"], loc["lng"]):
                    continue
                types = set(x.get("types", []))
                if types & {"country", "administrative_area_level_1"}:
                    continue
                label = short_addr(x.get("formatted_address", ""))
                approx = bool(types) and types <= COARSE_TYPES
                if approx:
                    # Google-ը գտել է միայն քաղաքը (օր.՝ «Վանաձոր»)՝ ցույց ենք տալիս գրված հասցեն + քաղաքը,
                    # կոորդինատները՝ քաղաքի (մոտավոր)
                    city = label.split(",")[0].strip()
                    label = q.strip() if (city_in(q) or city in q) else f"{q.strip()}, {city}"
                if not label or x.get("place_id") in seen or label in seen or len(out) >= 5:
                    continue
                seen.update({x.get("place_id"), label})
                out.append({"label": label, "lat": loc["lat"], "lng": loc["lng"], "approx": approx})
        if ctx.get("lat") is not None:
            out.sort(key=lambda p: (p["approx"], haversine_km(ctx["lat"], ctx["lng"], p["lat"], p["lng"])))
        else:
            out.sort(key=lambda p: p["approx"])
        return out

    async def route_km(self, a: tuple | str, b: tuple | str, road_factor: float = 1.3) -> float | None:
        """Ճանապարհային հեռավորություն։ Առանց key-ի՝ ուղիղ գծով × road_factor (եթե կոորդինատները հայտնի են)։"""
        if self.enabled:
            def wp(x):
                if isinstance(x, tuple):
                    return {"location": {"latLng": {"latitude": x[0], "longitude": x[1]}}}
                return {"address": x}
            try:
                r = await self.http.post(
                    "https://routes.googleapis.com/directions/v2:computeRoutes",
                    json={"origin": wp(a), "destination": wp(b), "travelMode": "DRIVE"},
                    headers={"X-Goog-Api-Key": self.key, "X-Goog-FieldMask": "routes.distanceMeters"})
                routes = r.json().get("routes") or []
                if routes and routes[0].get("distanceMeters"):
                    return routes[0]["distanceMeters"] / 1000
            except Exception as e:
                log.warning("Routes error: %s", e)
        if isinstance(a, tuple) and isinstance(b, tuple):
            return haversine_km(a[0], a[1], b[0], b[1]) * road_factor
        return None

    async def resolve_link(self, url: str) -> tuple[float, float] | None:
        """Google Maps հղում (այդ թվում՝ maps.app.goo.gl կարճ հղում) → կոորդինատներ։"""
        c = coords_from_url(url)
        if c or not self.http:
            return c
        for _ in range(4):
            if not re.search(r"goo\.gl|maps\.app", url, re.I):
                break
            try:
                r = await self.http.get(url, follow_redirects=False)
                loc = r.headers.get("location")
                if not loc:
                    break
                url = loc
            except Exception:
                break
        return coords_from_url(url)
