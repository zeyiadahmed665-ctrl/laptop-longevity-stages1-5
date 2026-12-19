import { createContext, useContext, useEffect, useState } from 'react'

// Centralized AR/EN localization. Keys are the English UI strings;
// t('Dashboard') returns Arabic when Arabic is selected.
const AR = {
  'Dashboard': 'لوحة التحكم', 'Full Scan': 'فحص كامل', 'Health Report': 'تقرير الصحة',
  'Byte Assistant': 'مساعد Byte', 'Settings': 'الإعدادات', 'About': 'حول التطبيق',
  'Welcome back': 'أهلًا بعودتك', 'Keep your laptop healthy and powerful': 'حافظ على صحة وقوة لابتوبك',
  'Online': 'متصل', 'Backend offline': 'الخادم المحلي غير متاح',
  'Health score': 'درجة الصحة', 'Reading your laptop…': 'جارٍ قراءة لابتوبك…',
  'Health analysis unavailable': 'تحليل الصحة غير متاح',
  'CPU Usage': 'استخدام المعالج', 'RAM': 'الرامات', 'Storage': 'التخزين', 'Battery': 'البطارية',
  'Sensor unavailable': 'المستشعر غير متاح', 'Loading': 'جارٍ التحميل', 'Live': 'مباشر',
  'Unavailable': 'غير متاح', 'Reading sensor…': 'جارٍ قراءة المستشعر…',
  'Plugged in': 'موصول بالشاحن', 'On battery': 'يعمل بالبطارية', 'No battery detected': 'لا توجد بطارية',
  'Health unavailable': 'الصحة غير متاحة',
  'Could not reach the local backend. Make sure the Laptop Longevity server is running, then': 'تعذر الوصول إلى الخادم المحلي. تأكد أن خادم Laptop Longevity يعمل، ثم',
  'try again': 'حاول مرة أخرى',
  'Real hardware and security scan of this machine. Works offline.': 'فحص حقيقي للهاردوير والأمان لهذا الجهاز. يعمل دون إنترنت.',
  'CPU & Performance': 'المعالج والأداء', 'RAM Analysis': 'تحليل الرامات',
  'Storage Health': 'صحة التخزين', 'Battery Health': 'صحة البطارية', 'Security Scan': 'فحص الأمان',
  'Waiting to start': 'في انتظار البدء', 'Scanning…': 'جارٍ الفحص…',
  'Not detected on this machine': 'غير موجود في هذا الجهاز', 'Not started': 'لم يبدأ',
  'Backend unreachable or scan failed': 'تعذر الوصول إلى الخادم أو فشل الفحص',
  'Starting security scan…': 'جارٍ بدء فحص الأمان…',
  'Security scan could not start': 'تعذر بدء فحص الأمان', 'Security scan failed': 'فشل فحص الأمان',
  'The scan could not run. Make sure the local backend is running, then try again.': 'تعذر تشغيل الفحص. تأكد أن الخادم المحلي يعمل ثم حاول مرة أخرى.',
  'Overall health score:': 'درجة الصحة العامة:', 'status:': 'الحالة:',
  'Your Laptop Health Report': 'تقرير صحة لابتوبك',
  'Detailed analysis and personalized recommendations': 'تحليل مفصل وتوصيات مخصصة',
  'Latest saved scan': 'آخر فحص محفوظ', 'Showing your latest scan': 'يُعرض آخر فحص لك',
  'the same report used by Full Scan and Health Report, kept on this device.': 'نفس التقرير المستخدم في الفحص الكامل وتقرير الصحة، محفوظ على هذا الجهاز.',
  'Not enough measured data for a health score yet': 'لا توجد بيانات مقاسة كافية لدرجة صحة بعد',
  'now': 'الآن', 'Honest limit: a browser cannot run Python or read deep hardware in RAM. The closest real version is this single self-contained file: standard library only, no libraries to install, runs temporarily on your device, listens only on 127.0.0.1, exits after the scan, and stores nothing except the report you save in this browser.': 'حد صريح: المتصفح لا يستطيع تشغيل Python أو قراءة الهاردوير العميق في الرام. أقرب نسخة حقيقية هي الملف الواحد المكتمل ده: مكتبة قياسية فقط، بدون أي مكتبات للتثبيت، بيشتغل مؤقتًا على جهازك، بيسمع على 127.0.0.1 فقط، بيقفل بعد الفحص، ومش بيخزن حاجة غير التقرير اللي تحفظه في المتصفح ده.', 'All device hardware': 'كل مواصفات الجهاز', 'Browser scan cannot read the CPU model and other deep fields — download the Full Scanner to show everything.': 'فحص المتصفح لا يستطيع قراءة موديل المعالج وباقي الحقول العميقة — نزّل الفاحص الكامل عشان كل حاجة تظهر.', 'Live load now': 'الحمل لحظي الآن', 'cores': 'أنوية', 'low': 'منخفضة', 'medium': 'متوسطة', 'high': 'عالية',
  'GPU': 'كارت الشاشة', 'Key Insights': 'أهم الملاحظات', 'Recommendations': 'التوصيات',
  'No measured problems found in this scan.': 'لا توجد مشاكل مقاسة في هذا الفحص.',
  'No recommendations from measured data.': 'لا توجد توصيات من البيانات المقاسة.',
  'Scan evidence': 'أدلة الفحص', 'Export failed.': 'فشل التصدير.',
  'Report exported: laptop-longevity-report.json': 'تم تصدير التقرير: laptop-longevity-report.json',
  'kept privately on this device': 'محفوظ بخصوصية على هذا الجهاز',
  'os': 'نظام التشغيل', 'cpu_model': 'موديل المعالج', 'storage_free_gb': 'التخزين الفارغ (GB)',
  'disk_smart_wear': 'استهلاك القرص SMART', 'cpu_temperature': 'حرارة المعالج',
  'Export Report': 'تصدير التقرير', 'Analyzing your laptop…': 'جارٍ تحليل لابتوبك…',
  'Could not reach the local backend.': 'تعذر الوصول إلى الخادم المحلي.',
  'Try again': 'حاول مرة أخرى', 'Overall Health': 'الصحة العامة',
  'Component Status': 'حالة المكونات', 'CPU': 'المعالج',
  'Key Insights': 'أهم الملاحظات', 'Recommendations': 'التوصيات',
  'No risks reported by the analysis.': 'لا توجد مخاطر في التحليل.',
  'No recommendations from the analysis.': 'لا توجد توصيات من التحليل.',
  'Export failed. Make sure the local backend is running.': 'فشل التصدير. تأكد أن الخادم المحلي يعمل.',
  'Your smart laptop companion': 'رفيقك الذكي للابتوب',
  'Explore More': 'استكشف المزيد',
  'Suggested questions based on this conversation': 'أسئلة مقترحة بناءً على هذه المحادثة',
  'Byte is thinking…': 'Byte يفكر…', 'Ask about your laptop…': 'اسأل عن لابتوبك…',
  'Copy': 'نسخ', 'Copied!': 'تم النسخ!', 'Send': 'إرسال',
  'This page will be built in a later stage.': 'ستُبنى هذه الصفحة في مرحلة لاحقة.',
  'Explain my latest scan results.': 'اشرح نتائج آخر فحص.',
  'How can I improve my laptop speed?': 'إزاي أزود سرعة اللابتوب؟',
  'Can I upgrade my RAM?': 'هل أقدر أزود الرامات؟',
  'How much RAM do I have now, based on my scan?': 'عندي رامات قد إيه دلوقتي حسب الفحص؟',
  'What is the maximum RAM my laptop supports?': 'إيه أقصى رامات يدعمها لابتوبي؟',
  'DDR4 or DDR5: how do I verify before buying?': 'DDR4 ولا DDR5؟ أتأكد إزاي قبل الشراء؟',
  'Explain my battery health from the scan results.': 'اشرح صحة البطارية من نتائج الفحص.',
  'Should I replace my battery now?': 'هل أستبدل البطارية دلوقتي؟',
  'How do I slow down battery wear?': 'إزاي أبطئ تآكل البطارية؟',
  'What causes my laptop to overheat?': 'إيه سبب سخونية اللابتوب؟',
  'How do I clean the fans safely?': 'أنضف المراوح بأمان إزاي؟',
  'When should thermal paste be replaced?': 'إمتى أغير المعجون الحراري؟',
  'Explain my overall health score.': 'اشرح درجة الصحة العامة.',
  'What is my most critical component?': 'إيه أخطر مكوّن عندي؟',
  'Give me a complete optimization plan.': 'اديني خطة تحسين كاملة.',
  'charge': 'شحن', 'Health': 'الصحة', 'Score': 'الدرجة', 'used': 'مستخدم', 'free': 'فارغ',
  'GHz now': 'GHz الآن', 'Measured data': 'البيانات المقاسة', 'Confidence': 'الثقة',
  'finding(s)': 'نتيجة', 'from': 'من', 'to': 'إلى',
  "Hello! I'm Byte, your laptop assistant. Ask me about hardware, upgrades, maintenance, buying guidance, or your scan results.":
    'أهلًا! أنا Byte، مساعدك للابتوب. اسألني عن الهاردوير أو الترقيات أو الصيانة أو الشراء أو نتائج الفحص.',
  'New Chat': 'محادثة جديدة',
  'Delete conversation': 'حذف المحادثة',
  'Delete this conversation permanently?': 'حذف هذه المحادثة نهائيًا؟',
  'CRITICAL': 'حرج', 'WARNING': 'تحذير', 'HEALTHY': 'سليم', 'INFO': 'معلومة',
  'RUNNING': 'جارٍ', 'DONE': 'تم', 'UNAVAILABLE': 'غير متاح', 'FAILED': 'فشل', 'WAITING': 'انتظار',
  'Scan your own laptop from this page. Your report stays on your device.': 'افحص لابتوبك من هذه الصفحة. تقريرك يبقى على جهازك.',
  'Detected device': 'الجهاز المكتشف', 'logical cores': 'نواة منطقية', 'physical': 'فعلية',
  'we scan this device, never the server': 'نفحص هذا الجهاز، لا السيرفر أبدًا',
  'Preliminary Browser Scan': 'فحص متصفح أولي',
  'Preliminary browser scan (not a full hardware scan): RAM and storage are estimates; battery health, disk wear, and CPU temperature are unavailable in a browser. Download the Full Scanner below for the complete report.':
    'فحص متصفح أولي (ليس فحص هاردوير كاملًا): الرامات والتخزين تقديريان؛ صحة البطارية واستهلاك القرص وحرارة المعالج غير متاحة في المتصفح. نزّل الفاحص الكامل بالأسفل للتقرير الكامل.',
  'You are offline: values were read locally; server analysis and Byte need internet.':
    'أنت دون إنترنت: قُرئت القيم محليًا؛ تحليل السيرفر وByte يحتاجان إنترنت.',
  'measured': 'مقاس', 'estimated': 'تقديري', 'unavailable': 'غير متاح',
  'health': 'صحة هاردوير', 'capacity': 'سعة/أداء', 'operating-condition': 'حالة تشغيل',
  'visitor_os': 'نظام التشغيل', 'cores': 'الأنوية', 'ram_gb': 'الرامات (GB)', 'gpu': 'كارت الشاشة',
  'battery_charge_percent': 'شحن البطارية %', 'battery_health_percent': 'صحة البطارية %',
  'storage_quota_gb': 'حصة تخزين المتصفح (GB)', 'cpu_temperature': 'حرارة المعالج',
  'disk_smart_wear': 'SMART/استهلاك القرص',
  'browser caps reported RAM at 8 GB': 'المتصفح يحد الرامات المعروضة عند 8GB',
  'browsers cannot read battery health': 'المتصفح لا يستطيع قراءة صحة البطارية',
  'browser storage quota, not real disk size': 'حصة تخزين المتصفح، ليست حجم القرص الحقيقي',
  'browsers cannot read CPU temperature': 'المتصفح لا يستطيع قراءة حرارة المعالج',
  'browsers cannot read SMART/disk wear': 'المتصفح لا يستطيع قراءة SMART/استهلاك القرص',
  'My saved reports (this device only)': 'تقاريري المحفوظة (هذا الجهاز فقط)',
  'Saved locally in your browser (IndexedDB). They are not uploaded to any server and stay here when you reopen the site.':
    'محفوظة محليًا في متصفحك (IndexedDB). لا تُرفع لأي سيرفر وتبقى هنا عند إعادة فتح الموقع.',
  'No saved reports yet. Run a scan and it will be kept here.': 'لا توجد تقارير محفوظة بعد. شغّل فحصًا وسيُحفظ هنا.',
  'browser': 'فحص متصفح', 'full-scanner': 'فاحص كامل', 'local-agent': 'وكيل محلي',
  'Open': 'فتح', 'Delete': 'حذف',
  'Download Full Scanner': 'تنزيل الفاحص الكامل', 'Scanner script (Python)': 'سكربت الفاحص (Python)',
  'For the complete hardware report, download the scanner, launch it yourself, then paste the pairing token it prints. Nothing runs or uploads without your approval.':
    'للتقرير الكامل، نزّل الفاحص وشغّله بنفسك ثم الصق رمز الاقتران الذي يطبعه. لا شيء يعمل أو يُرفع دون موافقتك.',
  'The Full Scanner reads CPU model/cores, RAM, GPU, storage, battery charge/health, disk SMART/wear and temperatures when your system and tools allow it; anything it cannot read is shown as unavailable with the reason. It needs Python 3 (python.org on Windows/macOS). The pairing token is single-use and expires in 10 minutes.':
    'الفاحص الكامل يقرأ موديل/أنوية المعالج والرامات وكارت الشاشة والتخزين وشحن/صحة البطارية وSMART/استهلاك القرص والحرارة عندما يسمح نظامك وأدواتك؛ وما لا يستطيع قراءته يظهر غير متاح مع السبب. يحتاج Python 3. رمز الاقتران لمرة واحدة وينتهي بعد 10 دقائق.',
  'Download the script plus your system launcher into the same folder.': 'نزّل السكربت ومشغّل نظامك في نفس المجلد.',
  'Launch the launcher yourself (Linux: sh full-scanner-linux.sh · Windows: double-click the .bat · macOS: double-click the .command).':
    'شغّل المشغّل بنفسك (لينكس: sh full-scanner-linux.sh · ويندوز: انقر مرتين على .bat · ماك: انقر مرتين على .command).',
  'Paste the pairing token it prints below and connect. Your report is saved on this device only.':
    'الصق رمز الاقتران بالأسفل واتصل. تقريرك يُحفظ على هذا الجهاز فقط.',
  'Pairing token': 'رمز الاقتران',
  'Scanning your device…': 'جارٍ فحص جهازك…',
  'Paste the pairing token printed by the scanner.': 'الصق رمز الاقتران الذي طبعه الفاحص.',
  'Invalid pairing token. Copy it exactly from the scanner window.': 'رمز اقتران غير صحيح. انسخه بالضبط من نافذة الفاحص.',
  'Could not reach the scanner. Make sure you launched it manually and it is still running.':
    'تعذر الوصول إلى الفاحص. تأكد أنك شغّلته يدويًا وأنه ما زال يعمل.',
  'Full report received and saved on this device': 'تم استلام التقرير الكامل وحفظه على هذا الجهاز',
  'wear': 'الاستهلاك', 'problem': 'مشكلة', 'module(s)': 'وحدة', 'cycles': 'دورة',
  'Unavailable in this scan': 'غير متاح في هذا الفحص',
  'Optional: I approve uploading this hardware summary (no files, no secrets, no identifiers) to get server insights. It is not stored on the server. Without this, nothing leaves my device.':
    'اختياري: أوافق على رفع ملخص الهاردوير هذا (بدون ملفات أو أسرار أو معرفات) للحصول على تحليل السيرفر. لا يُخزن على السيرفر. بدون هذا، لا شيء يغادر جهازي.',
  'Upload for insights': 'رفع للتحليل',
  'Upload failed. Your report is still saved locally on this device.': 'فشل الرفع. تقريرك ما زال محفوظًا محليًا على هذا الجهاز.',
  'Insights received. The server did not store your report.': 'تم استلام التحليل. السيرفر لم يخزن تقريرك.',
  'Security scan needs the local agent': 'فحص الأمان يحتاج الوكيل المحلي',
  'You are on the public website: we scan your device, never the server.':
    'أنت على الموقع العام: نفحص جهازك، لا السيرفر أبدًا.',
  'Run a preliminary browser scan or download the Full Scanner for the complete report.':
    'شغّل فحص متصفح أوليًا أو نزّل الفاحص الكامل للتقرير الكامل.',
  'Your latest saved report': 'آخر تقرير محفوظ لك', 'is kept on this device.': 'محفوظ على هذا الجهاز.',
  'Public website': 'الموقع العام', 'Permission-based diagnostics (read-only)': 'تشخيصات بإذن (قراءة فقط)', 'I approve running exactly this read-only command on my device': 'أوافق على تشغيل هذا الأمر بالضبط (قراءة فقط) على جهازي', 'Run diagnostic': 'تشغيل التشخيص', 'permission-denied': 'مرفوض — بدون إذن', 'Only allowlisted read-only commands run on your device through the local scanner. The exact command is shown before execution. Nothing is uploaded or sent to Byte without your consent. Uncheck to revoke approval.': 'أوامر قراءة فقط من قائمة مسموحة تعمل على جهازك عبر الفاحص المحلي. الأمر بالضبط يظهر قبل التنفيذ. لا شيء يُرفع أو يُرسل إلى Byte بدون موافقتك. ألغِ التحديد لسحب الموافقة.', 'Scan history & trend (this device)': 'سجل الفحوصات والاتجاه (هذا الجهاز)', 'Export CSV': 'تصدير CSV', 'Local agent: disconnected (public website — Browser Scan and Full Scanner still work)': 'الوكيل المحلي: غير متصل (موقع عام — فحص المتصفح والفاحص الكامل يعملان)', 'Local agent: connected': 'الوكيل المحلي: متصل',
  'Language': 'اللغة', 'Saved reports on this device': 'التقارير المحفوظة على هذا الجهاز',
  'Delete all local reports': 'حذف كل التقارير المحلية',
  'All locally saved reports were deleted from this device.': 'تم حذف كل التقارير المحفوظة محليًا من هذا الجهاز.',
  'Reports are stored only in this browser (IndexedDB) under a random local profile id. Nothing is uploaded unless you explicitly approve it on the Full Scan page.':
    'التقارير مخزنة فقط في هذا المتصفح (IndexedDB) تحت معرف ملف محلي عشوائي. لا شيء يُرفع إلا بموافقتك الصريحة في صفحة الفحص الكامل.',
  'scan your own laptop from one public link and keep your report privately on your device.':
    'افحص لابتوبك من رابط عام واحد واحتفظ بتقريرك بخصوصية على جهازك.',
  'Preliminary browser scan: measured / estimated / unavailable labels, never invented values.':
    'فحص متصفح أولي: تصنيفات مقاس/تقديري/غير متاح، بدون قيم مختلقة أبدًا.',
  'Full Scanner: a small program you download and launch yourself for CPU, GPU, RAM, storage, battery, SMART and temperatures when your system allows.':
    'الفاحص الكامل: برنامج صغير تنزّله وتشغّله بنفسك للمعالج وكارت الشاشة والرامات والتخزين والبطارية وSMART والحرارة عندما يسمح نظامك.',
  'Privacy: reports stay in your browser; upload only with your explicit consent, and the server does not store them.':
    'الخصوصية: التقارير تبقى في متصفحك؛ الرفع بموافقتك الصريحة فقط، والسيرفر لا يخزنها.',
  'Offline: after the page loads, browser scan, local scanner connection, and saved reports work without internet. Byte and server insights need internet.':
    'دون إنترنت: بعد تحميل الصفحة، فحص المتصفح والاتصال بالفاحص المحلي والتقارير المحفوظة تعمل دون إنترنت. Byte وتحليل السيرفر يحتاجان إنترنت.',
  'Byte explains your real saved report and never invents measurements.':
    'Byte يشرح تقريرك المحفوظ الحقيقي ولا يخترع قياسات أبدًا.',
  'Your latest locally saved report': 'آخر تقرير محفوظ محليًا لك',
  'kept privately on this device': 'محفوظ بخصوصية على هذا الجهاز',
  'No local report yet. Run a scan on the Full Scan page and your report will be kept here on your device.':
    'لا يوجد تقرير محلي بعد. شغّل فحصًا من صفحة الفحص الكامل وسيُحفظ تقريرك هنا على جهازك.',
  'Off by default: Byte receives only your message and conversation history. If you turn this on, the required technical fields from your latest locally saved scan are sent to the project server and Google Gemini so Byte can explain them. Personal identifiers are not included. It turns itself off after each message, and turning it off keeps future messages local-report-free.':
    'مغلق افتراضيًا: يتلقى Byte رسالتك وسجل المحادثة فقط. إذا فعّلته، تُرسل الحقول التقنية المطلوبة من أحدث فحص محفوظ محليًا إلى سيرفر المشروع وGoogle Gemini ليشرحها Byte. لا تُرفق معرفات شخصية. ويُغلق تلقائيًا بعد كل رسالة، وإيقافه يجعل الرسائل التالية دون أي تقرير محلي.',
  'Quick / Preliminary Device Check': 'فحص سريع / أولي للجهاز',
  'Quick / Preliminary Device Check uses the old local agent when it is already running on this device, otherwise it falls back to the limited browser scan. It is not the deep hardware scan. For the complete report, use Full Scanner v2 below: download it, launch it manually, and paste its pairing token.':
    'الفحص السريع / الأولي يستخدم الوكيل المحلي القديم إذا كان يعمل بالفعل على هذا الجهاز، وإلا يرجع إلى فحص المتصفح المحدود. ليس فحص الهاردوير العميق. للتقرير الكامل استخدم Full Scanner v2 بالأسفل: نزّله وشغّله يدويًا والصق رمز الاقتران.',
  'Full Scanner v2 — deep hardware scan': 'Full Scanner v2 — فحص هاردوير عميق',
  'This is the deep-scan path. Download Full Scanner v2, launch it yourself, then paste the pairing token it prints. Nothing runs or uploads without your approval.':
    'هذا هو مسار الفحص العميق. نزّل Full Scanner v2 وشغّله بنفسك ثم الصق رمز الاقتران الذي يطبعه. لا شيء يعمل أو يُرفع دون موافقتك.',
  'Connect & Run Full Scanner v2': 'اتصل وشغّل Full Scanner v2',
  'Reports are stored only in this browser (IndexedDB) under a random local profile id. Nothing is uploaded unless you explicitly approve it. Byte also does not read or send your latest scan unless you turn on “Include my latest scan with this message”; when on, only required technical fields go to the project server and Google Gemini, without personal identifiers.':
    'التقارير مخزنة فقط في هذا المتصفح (IndexedDB) تحت معرف ملف محلي عشوائي. لا شيء يُرفع إلا بموافقتك الصريحة. وByte لا يقرأ أو يرسل أحدث فحص إلا إذا فعّلت «إرفاق أحدث تقرير فحص مع هذه الرسالة»؛ وعند التفعيل تُرسل الحقول التقنية المطلوبة فقط إلى سيرفر المشروع وGoogle Gemini دون معرفات شخصية.',
  'Byte privacy: your latest scan is not read or sent by default. It is attached only if you enable “Include my latest scan with this message”, which sends required technical fields to the project server and Google Gemini without personal identifiers.':
    'خصوصية Byte: لا يُقرأ أحدث فحص ولا يُرسل افتراضيًا. يُرفق فقط إذا فعّلت «إرفاق أحدث تقرير فحص مع هذه الرسالة»، وعندها تُرسل الحقول التقنية المطلوبة إلى سيرفر المشروع وGoogle Gemini دون معرفات شخصية.',
  'Byte explains your real saved report only when you explicitly attach it, and never invents measurements.':
    'Byte يشرح تقريرك المحفوظ الحقيقي فقط عندما ترفقه صراحة، ولا يخترع قياسات أبدًا.',
  'One-Click Local Agent': 'الوكيل المحلي بضغطة واحدة',
  'Install the small local agent once, start it from its shortcut, then approve diagnostics here. No terminal, no admin, nothing uploaded. The agent listens only on 127.0.0.1, prints a pairing token, and exits by itself after 15 idle minutes.': 'ثبّت الوكيل المحلي الصغير مرة واحدة، شغّله من اختصاره، ثم وافق على التشخيصات هنا. بدون ترمينال، بدون أدمن، وبدون أي رفع. الوكيل بيسمع على 127.0.0.1 فقط، بيطبع رمز اقتران، وبيقفل لوحده بعد 15 دقيقة بدون نشاط.',
  'Cloud': 'السحابة', 'Agent': 'الوكيل', 'Permission': 'الإذن', 'Scanner': 'الفاحص',
  'Offline': 'غير متصل', 'Checking…': 'جارٍ التحقق…', 'Connected': 'متصل',
  'Disconnected': 'غير متصل', 'Approved': 'موافق', 'Denied': 'مرفوض', 'Pending': 'في الانتظار',
  'Running': 'جارٍ التشغيل', 'Completed': 'اكتمل', 'Failed': 'فشل', 'Idle': 'خامل',
  'Recheck': 'إعادة التحقق',
  'Agent not detected on this device. Download the installer for your system plus the agent script into the same folder, then run the installer — it installs per-user (no admin) and creates a start shortcut.': 'الوكيل غير موجود على هذا الجهاز. نزّل مثبّت نظامك وسكربت الوكيل في نفس المجلد، ثم شغّل المثبّت — بيثبّت لحسابك فقط (بدون أدمن) وبيععمل اختصار تشغيل.',
  'Download App for Windows (.bat)': 'نزّل التطبيق لويندوز (.bat)', 'Download App for Linux (.sh)': 'نزّل التطبيق للينكس (.sh)',
  'Download App for macOS (.command)': 'نزّل التطبيق لماك (.command)',
  'The app installs on your device like any program: double-click its icon to open Laptop Longevity locally and scan this device directly.': 'التطبيق بيتثبّت على جهازك زي أي برنامج: دوس دبل كليك على أيقونته عشان تفتح Laptop Longevity محليًا وتفحص الجهاز ده مباشرة.',
  'Agent script (full_scanner.py)': 'سكربت الوكيل (full_scanner.py)',
  'Put the installer and full_scanner.py in the same folder.': 'حط المثبّت وfull_scanner.py في نفس المجلد.',
  'Run the installer (Windows/macOS: double-click · Linux: sh install-agent-linux.sh). It copies the agent to': 'شغّل المثبّت (ويندوز/ماك: دبل كليك · لينكس: sh install-agent-linux.sh). بينسخ الوكيل إلى',
  'and creates a start shortcut. No admin needed.': 'وبيعمل اختصار تشغيل. بدون أدمن.',
  'Start the agent from its shortcut, then press Recheck above.': 'شغّل الوكيل من اختصاره، ثم اضغط إعادة التحقق بالأعلى.',
  'Paste the pairing token printed in the agent window and approve diagnostics.': 'الصق رمز الاقتران المطبوع في نافذة الوكيل ووافق على التشخيصات.',
  'Pairing token (printed in the agent window — required for diagnostics, scan and shutdown; the health check needs none)': 'رمز الاقتران (مطبوع في نافذة الوكيل — مطلوب للتشخيصات والفحص والإيقاف؛ فحص الحالة لا يحتاجه)',
  'Allow Device Diagnostics': 'السماح بتشخيصات الجهاز',
  'Install / Allow diagnostics': 'التثبيت / السماح بالتشخيصات', 'Close': 'إغلاق',
  'Revoke permission & stop agent': 'سحب الإذن وإيقاف الوكيل',
  'Permission: read-only device diagnostics': 'إذن: تشخيصات جهاز للقراءة فقط',
  'Approving runs exactly these allowlisted read-only commands on your device, one category at a time, then the full hardware scan. No admin, no personal files, no serial numbers or hostnames. Diagnostic output stays in this page — it is not saved into your report and not uploaded. The scan report is saved locally and shown on Dashboard and Health Report.': 'الموافقة بتشغّل بالضبط الأوامر المسموحة دي (قراءة فقط) على جهازك، فئة فئة، ثم فحص الهاردوير الكامل. بدون أدمن، بدون ملفات شخصية، بدون أرقام تسلسلية أو أسماء أجهزة. مخرجات التشخيص تبقى في الصفحة دي — لا تُحفظ في تقريرك ولا تُرفع. تقرير الفحص يُحفظ محليًا ويظهر في لوحة التحكم وتقرير الصحة.',
  'Approve & run all diagnostics + scan': 'موافق — شغّل كل التشخيصات + الفحص',
  'Reject': 'رفض', 'Running…': 'جارٍ التشغيل…',
  'System (manufacturer, model, OS, uptime)': 'النظام (الشركة، الموديل، نظام التشغيل، مدة التشغيل)',
  'CPU (model, cores, threads, load)': 'المعالج (الموديل، الأنوية، الخيوط، الحمل)',
  'Disk SMART / wear': 'SMART / استهلاك القرص', 'Temperatures': 'الحرارة',
  'Output (stays on this device)': 'المخرجات (تبقى على هذا الجهاز)',
  'Paste the pairing token printed in the agent window first.': 'الصق رمز الاقتران المطبوع في نافذة الوكيل أولًا.',
  'Diagnostics and scan completed. Your report is saved on this device and shown on Dashboard and Health Report.': 'اكتملت التشخيصات والفحص. تقريرك محفوظ على هذا الجهاز ويظهر في لوحة التحكم وتقرير الصحة.',
  'Stopped: permission was revoked.': 'توقف: تم سحب الإذن.',
  'Invalid pairing token. Copy it exactly from the agent window (it expires in 10 minutes; restart the agent for a new one).': 'رمز اقتران غير صحيح. انسخه بالضبط من نافذة الوكيل (بينتهي بعد 10 دقائق؛ أعد تشغيل الوكيل لرمز جديد).',
  'Could not reach the agent. Make sure it is still running, then press Recheck.': 'تعذر الوصول إلى الوكيل. تأكد أنه ما زال يعمل، ثم اضغط إعادة التحقق.',
  'Permission revoked and the agent was stopped.': 'تم سحب الإذن وإيقاف الوكيل.',
  'Permission revoked in this page. The agent also exits by itself after 15 idle minutes.': 'تم سحب الإذن في هذه الصفحة. الوكيل بيقفل لوحده أيضًا بعد 15 دقيقة بدون نشاط.',

  'Scan my device now': 'افحص جهازي الآن', 'Connecting…': 'جارٍ الاتصال…',
  'Connect automatically': 'اتصل تلقائيًا',
  'Paired automatically — no token to paste.': 'تم الاقتران تلقائيًا — مفيش رمز تلصقه.',
  'Manual fallback token (only if auto-pairing fails)': 'رمز يدوي احتياطي (بس لو الاقتران التلقائي فشل)',
  'Starting the agent on your device…': 'بشغّل الوكيل على جهازك…',
  'Agent found. Pairing automatically…': 'لقينا الوكيل. بنقترن تلقائيًا…',
  'Connected automatically. Approve diagnostics to see your full report.': 'اتصلنا تلقائيًا. وافق على التشخيصات عشان تشوف تقريرك الكامل.',
  'Agent not installed yet. Download the one installer below, double-click it once, then come back and click Scan my device now.': 'الوكيل مش مثبّت لسه. نزّل المثبّت الواحد اللي تحت ودوس عليه دبل كليك مرة واحدة، وبعدين ارجع ودوس افحص جهازي الآن.',
  'Pairing expired. Click Scan my device now to reconnect automatically.': 'الاقتران انتهى. دوس افحص جهازي الآن عشان نتصل تلقائيًا من جديد.',
  'Click Scan my device now: the agent starts on your device and pairs automatically — no terminal, no token to paste. First time only, download one installer and double-click it once (browser security). Nothing is uploaded.': 'دوس افحص جهازي الآن: الوكيل هيشتغل على جهازك ويقترن تلقائيًا — بدون ترمينال وبدون رمز تلصقه. أول مرة بس نزّل مثبّت واحد ودوس عليه دبل كليك (أمان المتصفح). مفيش حاجة بتترفع.',
  'First time only: download ONE installer for your system and double-click it. It installs everything itself — no terminal, no second file, no admin. Then come back here and click Scan my device now.': 'أول مرة بس: نزّل مثبّت واحد لنظامك ودوس عليه دبل كليك. هو هيثبّت كل حاجة بنفسه — بدون ترمينال وبدون ملف تاني وبدون أدمن. وبعدين ارجع هنا ودوس افحص جهازي الآن.',
  'Download the one installer above.': 'نزّل المثبّت الواحد اللي فوق.',
  'Double-click it once. It installs to': 'دوس عليه دبل كليك مرة واحدة. هيتثبّت في',
  'and registers the Scan button. No admin, no terminal.': 'وهيسجّل زرار الفحص. بدون أدمن وبدون ترمينال.',
  'Come back here and click Scan my device now — pairing and reports are automatic.': 'ارجع هنا ودوس افحص جهازي الآن — الاقتران والتقارير تلقائيين.',
  'Quick / Preliminary Device Check is the limited browser scan. For the complete report, click Scan my device now above — the agent starts and pairs automatically.': 'الفحص السريع / الأولي هو فحص المتصفح المحدود. للتقرير الكامل دوس افحص جهازي الآن فوق — الوكيل هيشتغل ويقترن تلقائيًا.',
  'Deep scan, direct: click Scan my device now and approve once. First time only, download the one installer for your system and double-click it. No terminal, no files to move, no token to paste.': 'فحص عميق مباشر: دوس افحص جهازي الآن ووافق مرة واحدة. أول مرة بس نزّل المثبّت الواحد لنظامك ودوس عليه دبل كليك. بدون ترمينال وبدون نقل ملفات وبدون رمز تلصقه.',
  'First time only: download the one installer and double-click it.': 'أول مرة بس: نزّل المثبّت الواحد ودوس عليه دبل كليك.',
  'Click Scan my device now and approve diagnostics once.': 'دوس افحص جهازي الآن ووافق على التشخيصات مرة واحدة.',
  'Your full report appears here and on Dashboard / Health Report, saved on this device only.': 'تقريرك الكامل هيظهر هنا وفي لوحة التحكم / تقرير الصحة، محفوظ على جهازك بس.',
  'The agent reads CPU model/cores, RAM, GPU, storage, battery charge/health, disk SMART/wear and temperatures when your system and tools allow it; anything it cannot read is shown as unavailable with the reason. It needs Python 3 (python.org on Windows/macOS).': 'الوكيل بيقرأ موديل المعالج وأنويته والرام وكارت الشاشة والتخزين وشحن وصحة البطارية وSMART/استهلاك القرص والحرارة لما نظامك وأدواتك تسمح؛ وأي حاجة مش قادر يقراها بتظهر غير متاحة مع السبب. بيحتاج Python 3 (من python.org على ويندوز/ماك).',
}

// Backend analysis text is generated in Arabic. When English is selected,
// known backend phrases are translated for display; numbers and model
// names pass through unchanged.
const BACKEND_EN = [
  ['البطارية أقل من حد الاستبدال (70%)', 'Battery below replacement threshold (70%)'],
  ['البطارية (تصل 70% سعة)', 'Battery (reaching 70% capacity)'],
  ['صحة حالية', 'current health'],
  ['استبدل البطارية في أقرب وقت — الصحة الحالية أقل من حد الاستبدال.', 'Replace the battery as soon as possible — current health is below the replacement threshold.'],
  ['الصحة الحالية', 'Current health'], ['وحد الاستبدال 70%.', 'replacement threshold 70%.'],
  ['جهّز بطارية بديلة خلال', 'Prepare a replacement battery within'], ['شهر', 'month(s)'],
  ['السعة قربت من حد الاستبدال (70%).', 'Capacity is near the replacement threshold (70%).'],
  ['حدّد الشحن عند 80% (Battery Limit من BIOS/برنامج الشركة)', 'Limit charging to 80% (Battery Limit in BIOS/vendor software)'],
  ['الشحن الكامل والحرارة العالية هما أكبر سبب لتآكل ليثيوم-أيون.', 'Full charging and high heat are the biggest causes of lithium-ion wear.'],
  ['اشتغل على البطارية بين 20% و80% بدل التوصيل الدائم', 'Use the battery between 20% and 80% instead of staying plugged in'],
  ['يقلل الإجهاد الكيميائي.', 'Reduces chemical stress.'],
  ['استهلاك القرص (Wear مقاس)', 'Disk wear (measured)'],
  ['SMART يتوقع فشل القرص', 'SMART predicts disk failure'],
  ['حرارة معالج مرتفعة (مقاسة)', 'High CPU temperature (measured)'],
  ['صحة مقاسة حالية', 'measured current health'], ['Wear مقاس', 'measured wear'],
  ['زوّد الرامات إلى 16GB (لو الجهاز يسمح)', 'Upgrade RAM to 16GB (if the device allows)'],
  ['تقلل ضغط التخزين (Paging) وتطوّل مدة الاستخدام.', 'Reduces paging pressure and extends usable life.'],
  ['خد نسخة احتياطية دورية للملفات المهمة', 'Back up important files regularly'],
  ['أي قرص قد يفشل قبل التوقعات.', 'Any drive can fail earlier than expected.'],
  ['% صحة', '% health'], ['دورة', 'cycles'], ['متاح', 'available'], ['فاضي', 'free'],
  ['كتابة', 'written'], ['تقدير', 'estimate'], ['غير معروف', 'Unknown'],
  ['منفصل', 'Discrete'], ['مدمج', 'Integrated'], ['نواة', 'cores'], ['ساعة/يوم', 'h/day'],
  ['فئة معالج', 'CPU class'], ['متوسط', 'mid-range'], ['فئة', 'class'], ['متوسط (تقدير)', 'mid-range (estimate)'],
  ['لم يتم العثور على بطارية يمكن قراءتها.', 'No readable battery was found.'],
  ['Byte is not configured yet: set the GEMINI_API_KEY environment variable on the backend, then restart the server.',
   'Byte is not configured yet: set the GEMINI_API_KEY environment variable on the backend, then restart the server.'],
]

const LangContext = createContext({ lang: 'en', setLang: () => {}, t: (s) => s, tb: (s) => s })

export function LangProvider({ children }) {
  const [lang, setLang] = useState(() => localStorage.getItem('ll-lang') || 'en')
  useEffect(() => {
    localStorage.setItem('ll-lang', lang)
    document.documentElement.lang = lang
    document.documentElement.dir = lang === 'ar' ? 'rtl' : 'ltr'
  }, [lang])
  const t = (s) => (typeof s !== 'string' ? '' : lang === 'ar' ? AR[s] || s : s)
  const tb = (text) => {
    if (typeof text !== 'string' || !text) return ''
    if (lang === 'ar') return text
    let out = String(text)
    for (const [ar, en] of BACKEND_EN) out = out.split(ar).join(en)
    return out
  }
  return <LangContext.Provider value={{ lang, setLang, t, tb }}>{children}</LangContext.Provider>
}

export function useLang() {
  return useContext(LangContext)
}

