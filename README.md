# Laptop Longevity Master v2 — قراءة حقيقية من أي جهاز

## التشغيل (أي جهاز، حتى لو بعتّه لحد)
| النظام | الأمر |
|---|---|
| Windows | دبل كليك على **start.bat** (يطلب Administrator، يجهّز بايثون أول مرة، يفتح المتصفح) |
| Linux / macOS | `./start.sh` (أو `sudo ./start.sh` لقراءات SMART) |
| بدون بايثون | شغّل `build_exe.bat` مرة على ويندوز → `dist\LaptopLongevity.exe` ملف واحد تبعته لأي حد |

كل جهاز بيقرا **نفسه** هو، مفيش أي بيانات ثابتة. اختبار: `python -m pytest -q`.

## بيقرا إيه فعلًا
| القراءة | Windows | Linux | macOS |
|---|---|---|---|
| المعالج / الأنوية / الرامات (نوع وسرعة) / الكارت + VRAM | CIM + registry + nvidia-smi | /proc + lspci + nvidia-smi | sysctl + system_profiler |
| تاريخ BIOS / تثبيت النظام / نوع الجهاز (لابتوب أو مكتبي) | CIM | /sys/class/dmi | .AppleSetupDone |
| سعة البطارية ودورات الشحن وسجل السعة | powercfg + CIM (احتياطي) | /sys/class/power_supply | ioreg |
| متوسط ساعات التشغيل اليومية الحقيقي | سجل استخدام البطارية | ساعات القرص ÷ العمر | ساعات القرص ÷ العمر |
| Wear / إجمالي الكتابة / ساعات التشغيل / أخطاء القرص | Storage counters + smartctl | smartctl | smartctl + diskutil |
| الحرارة | ThermalZone + nvidia-smi | hwmon (psutil) | — |
| حمل المعالج، شحن البطارية، المساحة الفاضية | psutil | psutil | psutil |

أي قيمة مش متاحة بتتعلّم **«تقدير»** في لوحة «مصدر كل رقم» مع ذكر المصدر. مفيش رقم بيتخترع.

## الذكاء المنطقي (inference.py)
- **عمر الجهاز:** تاريخ BIOS/تثبيت النظام، متصحّح بنافذة جيل المعالج (لو الـ BIOS اتحدّث بعد الشراء بيتكشف ويتعدّل).
- **TBW الحقيقي:** إجمالي الكتابة الفعلي ÷ نسبة الاستهلاك الفعلية (بدل رقم افتراضي).
- **سجل الفحوصات** `~/.laptop-longevity/history.jsonl`: بعد 30 يوم ميل البطارية يتحسب من قياساتك، وبعد 14 يوم معدل كتابة القرص يتقاس. `DELETE /api/history` يمسحه.

## 🎨 الواجهة (UI v3)
Preloader بعدّاد % مربوط بمراحل حقيقية (الصفحة ← الخطوط ← اكتشاف الـ Agent) · خلفية نجوم Canvas · شريط تنقّل pill عائم مع مؤشر منزلق وscroll-spy · هيرو بعمودين مع **كارت هوية الجهاز 3D** (CSS 3D: ميل مع المؤشر + لمعان + تأرجح) بيعرض بيانات جهازك بعد الفحص · ظهور متدرّج للعناصر · تابات فلترة (مقاس/تقدير، وخطر/مشبوه/للمراجعة) · زرار ✨ لإيقاف المؤثرات · يحترم `prefers-reduced-motion`. مفيش أي مكتبة أو build جديد (Vanilla CSS/JS). الصفحة بتشتغل حتى بدون إنترنت (الرسوم البيانية بس بتحتاج Chart.js من CDN).

بعد الفحص المحلي تظهر لوحة **تاريخ الفحوصات**: رسم زمني لصحة البطارية وWear وإجمالي الكتابة عند توفرها، مع توضيح عدد الفحوصات والفترة الزمنية. زر «مسح سجل هذا الجهاز» يمسح سجل الجهاز الحالي فقط بعد تأكيد المستخدم. endpoint اللوحة هو `GET /api/history/trend`، والقيم غير المتاحة تظل `null` ولا يتم تقديرها داخل السجل.

## 🛡️ فحص الأمان (scanner.py)
- **ملفات:** متنكّرة (صورة/PDF محتواها برنامج، امتداد مزدوج، حرف RTL)، سكربتات خبيثة (PowerShell مشفّر، certutil/mshta، reverse shell، تعدين، فدية)، برامج مضغوطة في مجلدات مؤقتة، بصمات SHA-256 معروفة (`data/known_bad_hashes.txt`).
- **نظام:** حالة Defender والجدار والاستثناءات وتهديدات Defender المسجّلة، التشغيل التلقائي والمهام المجدولة والخدمات وWMI وملف hosts (ويندوز)، cron/systemd/launchd/`ld.so.preload` (لينكس/ماك)، عمليات شغّالة من Temp أو منتحلة لاسم عملية نظام.
- **محركات إضافية لو موجودة:** ClamAV تلقائيًا، Defender بخيار «Start-MpScan»، VirusTotal بالبصمات فقط لو ضبطت `VT_API_KEY`.
- **عزل:** نقل قابل للاسترجاع إلى `~/.laptop-longevity/quarantine`، وملفات النظام محمية. مفيش حذف تلقائي.
- **حدود صريحة:** فحص ذكي (Heuristics) مش بديل لمضاد فيروسات؛ «مفيش نتائج» لا تعني «نظيف 100%». ممكن يظهر إنذار كاذب لأدوات أمنية مشروعة.

## الأمان
- السيرفر المحلي يرد على `127.0.0.1` فقط ويرفض أي Origin/Host غريب (موقع خارجي مايقدرش يقرا بيانات جهازك).
- على Vercel/السحابة (`VERCEL` أو `LLM_CLOUD=1`): `/api/scan` يرجّع 403 لأن السيرفر مايقدرش يقرا جهاز الزائر، ويوجد «فحص سريع من المتصفح» محدود + رابط تنزيل الـ Agent `/download/agent.zip`. لو عايز موقع مستضاف يكلّم الـ Agent المحلي: `LLM_ALLOWED_ORIGINS=https://your-site.vercel.app`.

## ملاحظات صريحة
- تقرير البطارية المترجَم (عربي) بيتقرا بالترتيب؛ لو الوحدة اتترجمت بيرجع للقراءة من CIM تلقائيًا.
- إجمالي كتابة القرص الحقيقي يحتاج smartmontools (`winget install smartmontools`) + Admin؛ بدونه بيتعلّم تقدير.
- `build_exe.bat` وقراءات ويندوز/ماك اتكتبت واتختبرت منطقيًا بمحاكاة، لكن اتجربت فعليًا على لينكس فقط: جرّبها على جهازك أول.
- التوقعات نماذج إحصائية وليست ضمانًا.

الملفات: `app.py` (API + المحرك) · `collectors.py` (قراءة العتاد) · `parsers.py` · `inference.py` · `history.py` · `analytics.py`/`analysis.py` (NumPy/Pandas/Matplotlib) · `index.html` · `guide.html` (دليل المشروع، على `/guide`).


## خصوصية Byte ومسارات الفحص
- تقارير الفحص محلية في IndexedDB ولا تُرفع تلقائيًا.
- Byte لا يقرأ ولا يرسل أحدث تقرير افتراضيًا. خيار «إرفاق أحدث تقرير فحص مع هذه الرسالة» مغلق افتراضيًا؛ عند تفعيله فقط تُرسل الحقول التقنية المطلوبة إلى سيرفر المشروع وGoogle Gemini دون معرفات شخصية، ويرفض الـ backend أي سياق فحص بلا موافقة صريحة وينقّيه مرة أخرى.
- «Quick / Preliminary Device Check» هو مسار الوكيل المحلي القديم أو فحص المتصفح المحدود، وليس فحصًا عميقًا. المسار العميق هو **Full Scanner v2**: تنزيل وتشغيل يدوي ورمز اقتران عبر localhost:8765.

## One-Click Local Agent (Full Scan page)
- The website probes `http://127.0.0.1:8765/health` (no token, no hardware data; version + capabilities only) and shows Cloud online/offline, Agent connected/disconnected, Permission pending/approved/denied, Scanner idle/running/completed/failed.
- One click, direct: "Scan my device now" launches the agent via the `laptop-longevity://` protocol with a one-time nonce and auto-pairs (allowed origin only) — no terminal, no token pasting. Manual token remains a collapsed fallback.
- First time only (browser security): ONE installer per OS (`install-agent-windows.bat` / `install-agent-linux.sh` / `install-agent-macos.command`) with the agent AND the full local app embedded — no second file, no same-folder step, no admin. Double-click installs per-user, registers the protocol handler, creates a "Laptop Longevity" desktop icon that opens the full app locally (UI + backend on 127.0.0.1, scans this device directly), and installs minimal Python libraries once if missing (needs internet). The website also offers it as "Download App".
- `/health` needs no token; diagnostics, scan and shutdown require the auto-paired token (single-use for the scan, 10-minute expiry).
- "Allow Device Diagnostics" lists the 8 categories (system, cpu, ram, gpu, storage, smart, battery, temps) with the exact allowlisted read-only commands for the OS. Approve runs them sequentially with per-category progress (measured/unavailable/permission-denied), then the full scan, saved locally via the canonical scan flow (Dashboard/Health Report). Diagnostic raw output stays in the page: never saved into the report, never uploaded. Reject runs nothing; Revoke cancels and stops the agent via `POST /shutdown`.
- Session lifecycle: the agent auto-exits after 15 minutes without authenticated activity (`--idle-timeout` to change), cleans its own tracked temp directory, and binds only to 127.0.0.1.
- Windows/macOS installers and diagnostic commands are written from the same logic and simulated in tests; they still need verification on real Windows/macOS machines. Linux is verified end-to-end.
