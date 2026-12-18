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
  'Health unavailable': 'الصحة غير متاحة', 'Run Full Scan': 'تشغيل الفحص الكامل',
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
  ['الـ SSD/HDD (استهلاك 90% عمر)', 'SSD/HDD (90% life consumed)'],
  ['TBW مقدّر', 'estimated TBW'], ['TBW فعلي', 'actual TBW'],
  ['المعجون الحراري (استبدال)', 'Thermal paste (replacement)'],
  ['المراوح (صيانة/استبدال)', 'Fans (maintenance/replacement)'],
  ['السيليكون (CPU/GPU)', 'Silicon (CPU/GPU)'],
  ['غيّر المعجون الحراري خلال', 'Replace thermal paste within'],
  ['ارتفاع الحرارة يختصر عمر السيليكون والبطارية.', 'High heat shortens silicon and battery life.'],
  ['نضّف المراوح والمداخل من الغبار (هواء مضغوط كل 6 شهور)', 'Clean fans and vents from dust (compressed air every 6 months)'],
  ['تنظيف المراوح أرخص طريقة لخفض الحرارة.', 'Cleaning fans is the cheapest way to reduce heat.'],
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
  const t = (s) => (lang === 'ar' ? AR[s] || s : s)
  const tb = (text) => {
    if (!text || lang === 'ar') return text
    let out = String(text)
    for (const [ar, en] of BACKEND_EN) out = out.split(ar).join(en)
    return out
  }
  return <LangContext.Provider value={{ lang, setLang, t, tb }}>{children}</LangContext.Provider>
}

export function useLang() {
  return useContext(LangContext)
}
