# 🚕 TaxiMaxi — Telegram տաքսու բոտ

Մեկ բոտ ուղևորների, վարորդների և ադմինների համար։ Python + PostgreSQL, տեղադրվում է Render-ում կամ Railway-ում։
Լեզուներ՝ 🇦🇲 հայերեն, 🇷🇺 ռուսերեն, 🇬🇧 անգլերեն։

> Python տարբերակ Google Apps Script-ի նախկին տարբերակից։ Բոլոր հնարավորությունները պահպանված են։

## Հնարավորություններ

**Ուղևոր**
- Պատվեր՝ տեղադրություն / հասցե / վայրի անուն / Google Maps հղում / կոորդինատներ
- Հասցեի տարբերակներ (Google + ձեր «Անվանված վայրերը»), ուղևորի քաղաքի հաշվառմամբ
- ⭐ Սիրելի հասցեներ, պատվերի չեղարկում, պատմություն, սակագներ
- Մեքենայի շարժը քարտեզի վրա (Telegram Live Location) + հեռավորություն / ժամանման ժամանակ
- Վարորդի գնահատում

**Վարորդ**
- «🚖 Դառնալ վարորդ» հայտ (լուսանկարներով) → ադմինի հաստատում
- Պատվերներ միայն իր սակագներով և մոտակա շառավղում (ալիքներով՝ 3 → 7 → 15 կմ → բոլորին)
- Առցանց / անցանց, Live Location, «Տեղում եմ / Սկսել / Ավարտել / Հրաժարվել»
- 💰 Եկամուտ՝ օր / շաբաթ / ամիս, ◀️ ▶️ սլաքներով

**Ադմին** (`/admin` կամ «🛠 Ադմինի վահանակ»)
- 👑 **Սուպերադմին**՝ Render-ի `ADMIN_IDS`-ում նշվածները։ Միայն նրանք կարող են փոխել սակագները, ուղարկել ծանուցումներ,
  ներմուծել տվյալներ, արգելափակել վարորդներին և ավելացնել / հեռացնել ադմիններ (👑 Ադմիններ)։
- 🛠 **Ադմին**՝ ավելացվում է բոտից։ Տեսնում է վերլուծությունը, վարորդներին, հայտերը, ակտիվ պատվերները, վայրերը։
- 📊 Վերլուծություն՝ այսօր / 7 / 30 օր
- 👥 Վարորդներ՝ քարտ, սակագների նշում, ⛔ արգելափակում պատճառով, ապաարգելափակում, անհատական հաղորդագրություն
- 📨 Ծանուցումներ՝ բոլոր վարորդներին / առցանց վարորդներին / ուղևորներին (տեքստ կամ լուսանկար)
- 💳 Սակագների խմբագրում (երեք լեզվով անուններ), նոր սակագին, թաքցնել / ցուցադրել
- 📌 Անվանված վայրեր (օր.՝ «Դաչա Թեժ լեռ»)
- 📝 Վարորդների հայտեր, 🚕 ակտիվ պատվերներ
- 📥 Ներմուծում Google Sheets-ից (.xlsx / .csv ֆայլ ուղարկելով)

## Կառուցվածք

```
taximaxi/
  app.py        վեբ սերվեր (webhook) + ֆոնային ցիկլ (ալիքներ, ժամկետներ, ծանուցումներ)
  router.py     հաղորդագրությունների և կոճակների բաշխում
  passenger.py  ուղևորի պատվեր, հասցեներ, սիրելիներ
  driver.py     վարորդի հայտ, պատվերի ընթացք, եկամուտ
  dispatch.py   սակագներ, մոտակա վարորդների որոնում, քարտեզի հետևում
  admin.py      ադմինի վահանակ
  texts.py      թարգմանություններ (hy / ru / en)
  geo.py        Google Maps, քաղաքներ, հեռավորություն
  db.py         PostgreSQL (asyncpg) / SQLite (թեստեր), աղյուսակներ
scripts/import_sheets.py   տվյալների տեղափոխում Google Sheets-ից
tests/                     թեստեր (pytest)
```

## Տեղադրում Render-ում

1. [render.com](https://render.com) → **New → Blueprint** → ընտրեք այս ռեպոն։
   Render-ը կկարդա `render.yaml`-ը և կստեղծի վեբ ծառայությունը և PostgreSQL բազան։
2. Լրացրեք պահանջվող փոփոխականները՝ `BOT_TOKEN`, `ADMIN_IDS`, `GOOGLE_MAPS_API_KEY` (ոչ պարտադիր), `DRIVER_CODE`։
3. **Apply**։ Գործարկվելիս բոտը ինքն է կարգավորում Telegram-ի webhook-ը (`https://…onrender.com/webhook`)։
4. Ստուգեք՝ `https://<ձեր-ծառայությունը>.onrender.com/webhook-info` → `last_error_message` պետք է դատարկ լինի։

> ⚠️ Render-ի **անվճար** վեբ ծառայությունը «քնում» է անգործության ժամանակ, իսկ անվճար բազան ունի ժամկետ։
> Իրական աշխատանքի համար ընտրեք վճարովի պլաններ (ընթացիկ գները՝ render.com/pricing)։
> Քնած ծառայությունում որոնման ալիքներն ու պատվերների ժամկետները չեն աշխատում։

## Տեղադրում Railway-ում

1. [railway.com](https://railway.com) → **New Project → Deploy from GitHub repo** → այս ռեպոն
   (կօգտագործվի `Dockerfile`-ը և `railway.json`-ը)։
2. Նույն նախագծում **+ New → Database → PostgreSQL**։
3. Ծառայության **Variables**-ում ավելացրեք՝
   `BOT_TOKEN`, `ADMIN_IDS`, `DATABASE_URL = ${{Postgres.DATABASE_URL}}`, ըստ ցանկության `GOOGLE_MAPS_API_KEY`։
4. **Settings → Networking → Generate Domain**։ Railway-ը տալիս է `RAILWAY_PUBLIC_DOMAIN`, և բոտը ինքն է կարգավորում webhook-ը։

## Փոփոխականներ (Environment)

| Անուն | Պարտադիր | Նկարագրություն |
|---|---|---|
| `BOT_TOKEN` | ✅ | @BotFather-ի տոկենը |
| `DATABASE_URL` | ✅ | `postgres://…` (Render/Railway-ը տալիս են ինքնաբերաբար) |
| `ADMIN_IDS` | | Սուպերադմինների chat_id-ներ, ստորակետով՝ `297089284`։ Մյուս ադմինները ավելացվում են բոտից |
| `GOOGLE_MAPS_API_KEY` | | Հասցեների որոնում և ճշգրիտ կիլոմետրեր (տե՛ս ներքևում) |
| `DRIVER_CODE` | | `/driver ԿՈԴ`՝ արագ գրանցում առանց հաստատման (լռելյայն՝ 2468) |
| `PUBLIC_URL` | | Ձեր դոմենը, եթե ոչ Render/Railway |
| `WEBHOOK_SECRET` | | Webhook-ի գաղտնի բանալի (լռելյայն՝ տոկենից ստացված) |
| `BOT_NAME` | | Ողջույնի տեքստում (լռելյայն՝ TaxiMaxi) |
| `CITY_HINT` | | Լռելյայն քաղաք (լռելյայն՝ Երևան) |
| `DEFAULT_DRIVER_TARIFFS` | | Նոր վարորդի սակագները (լռելյայն՝ `econom`) |
| `DRIVER_PHOTOS` | | Հայտում պահանջել լուսանկարներ (`true` / `false`) |
| `WAVE_SEC`, `ORDER_TIMEOUT_MIN` | | Ալիքների միջակայքը (վրկ) և պատվերի ժամկետը (րոպե) |

## Google Maps API key

Apps Script-ի ներկառուցված Maps-ը Python-ում հասանելի չէ, ուստի պետք է key։
Առանց key-ի բոտն աշխատում է, բայց Google-ով հասցեների որոնում չկա, իսկ կիլոմետրերը հաշվվում են մոտավոր (ուղիղ գծով)։

1. [console.cloud.google.com](https://console.cloud.google.com) → նոր նախագիծ → միացրեք **Billing**։
2. **APIs & Services → Library** → միացրեք **Geocoding API** և **Routes API**։
3. **Credentials → Create credentials → API key**։ **API restrictions**-ում թողեք միայն այս երկու API-ն։
4. Key-ը գրեք `GOOGLE_MAPS_API_KEY` փոփոխականում։

Google-ը ամեն ամիս տալիս է անվճար սահմանաչափ, ընթացիկ թվերը՝ [գնացուցակում](https://developers.google.com/maps/billing-and-pricing/pricing)։

## Տեղափոխում Apps Script տարբերակից

1. **Կանգնեցրեք հին բոտը** Apps Script-ում՝
   - ⏰ **Triggers** → ջնջեք `escalateOrders` և `continueBroadcast` տրիգերները.
   - **Deploy → Manage deployments** → **Archive**։
   (Նոր բոտը գործարկվելիս ինքն է փոխում webhook-ը, հին Apps Script-ի `setWebhook`-ը այլևս մի գործարկեք։)
2. Google Sheets-ում՝ **⋮ → Share & export → Save as → Microsoft Excel (.xlsx)** (կամ համակարգչից՝ File → Download → .xlsx)։
3. Բոտում՝ **🛠 Ադմինի վահանակ → 📥 Ներմուծում** և ուղարկեք .xlsx ֆայլը։ Բոտը կներմուծի Users, Drivers, Orders,
   Favorites, Places, Tariffs թերթերը և կցույց տա արդյունքը։ Կարելի է ուղարկել նաև առանձին .csv ֆայլեր։
   Կրկնակի ներմուծումն անվտանգ է, իսկ հին «ակտիվ» պատվերները փակվում են որպես չեղարկված։

Համակարգչից նույնը՝ `DATABASE_URL="postgres://…" python scripts/import_sheets.py taxi.xlsx`

## Տեղական գործարկում

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # լրացրեք BOT_TOKEN, DATABASE_URL=sqlite:///taximaxi.db
python -m taximaxi polling    # առանց հանրային URL-ի
pytest                        # թեստեր
```

## Հրամաններ

| Հրաման | Ով | Ինչ է անում |
|---|---|---|
| `/start` | բոլորը | Մենյու |
| `/language` | բոլորը | Լեզվի ընտրություն |
| `/driver ԿՈԴ` | վարորդ | Արագ գրանցում առանց հաստատման |
| `/admin` | ադմին | Վահանակ |
| `/stats` | ադմին | Այսօրվա վիճակագրություն |
| `/pending` | ադմին | Սպասող հայտեր |
