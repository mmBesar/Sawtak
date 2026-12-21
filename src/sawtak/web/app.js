// SPDX-License-Identifier: AGPL-3.0-or-later
// Sawtak web page. Plain JavaScript, no libraries, no internet needed.
"use strict";

// ---------------------------------------------------------------- themes
// Catppuccin (all four flavours) + AMOLED + one of our own ("Nile"). Every accent is selectable.
const ACCENTS = ["rosewater","flamingo","pink","mauve","red","maroon","peach","yellow","green","teal","sky","sapphire","blue","lavender"];
const mk = (base, mantle, crust, s0, s1, s2, o0, text, sub, acc, dark = true) =>
  ({ base, mantle, crust, s0, s1, s2, o0, text, sub, dark, acc: Object.fromEntries(ACCENTS.map((n, i) => [n, acc[i]])) });
const MOCHA_ACC = ["#f5e0dc","#f2cdcd","#f5c2e7","#cba6f7","#f38ba8","#eba0ac","#fab387","#f9e2af","#a6e3a1","#94e2d5","#89dceb","#74c7ec","#89b4fa","#b4befe"];
const THEMES = {
  mocha:     mk("#1e1e2e","#181825","#11111b","#313244","#45475a","#585b70","#6c7086","#cdd6f4","#a6adc8", MOCHA_ACC),
  macchiato: mk("#24273a","#1e2030","#181926","#363a4f","#494d64","#5b6078","#6e738d","#cad3f5","#a5adcb",
    ["#f4dbd6","#f0c6c6","#f5bde6","#c6a0f6","#ed8796","#ee99a0","#f5a97f","#eed49f","#a6da95","#8bd5ca","#91d7e3","#7dc4e4","#8aadf4","#b7bdf8"]),
  frappe:    mk("#303446","#292c3c","#232634","#414559","#51576d","#626880","#737994","#c6d0f5","#a5adce",
    ["#f2d5cf","#eebebe","#f4b8e4","#ca9ee6","#e78284","#ea999c","#ef9f76","#e5c890","#a6d189","#81c8be","#99d1db","#85c1dc","#8caaee","#babbf1"]),
  latte:     mk("#eff1f5","#e6e9ef","#dce0e8","#ccd0da","#bcc0cc","#acb0be","#9ca0b0","#4c4f69","#6c6f85",
    ["#dc8a78","#dd7878","#ea76cb","#8839ef","#d20f39","#e64553","#fe640b","#df8e1d","#40a02b","#179299","#04a5e5","#209fb5","#1e66f5","#7287fd"], false),
  amoled:    mk("#000000","#000000","#000000","#111111","#1c1c1c","#2a2a2a","#555555","#e6e9f5","#a6adc8", MOCHA_ACC),
  nile:      mk("#0d1b24","#0a141b","#070e13","#16303d","#1f4153","#2b5870","#4d7a8f","#d7ecf2","#9dbccb", MOCHA_ACC),
};

// ---------------------------------------------------------------- texts (Arabic is the default)
const T = {
  ar: {
    brand: "صوتك", dictionary: "القاموس", settings: "الإعدادات", back: "رجوع", save: "حفظ", saved: "تم الحفظ", download: "تنزيل SRT",
    s1_title: "١ · الترجمة العربية", drop_title: "اسحب الفيديو أو الصوت هنا", drop_sub: "أو اضغط للاختيار · mp4 · mkv · wav · mp3 · m4a",
    stage1: "ترجمة عربية", stage2: "ترجمة إنجليزية", stage3: "دبلجة بصوتك",
    in1: "الدخل: أي صوت أو فيديو", out1: "الخرج: ملف SRT عربي",
    in2: "الدخل: أي ملف SRT عربي", out2: "الخرج: ملف SRT إنجليزي",
    in3: "الدخل: نص أو SRT إنجليزي + عينة من صوتك", out3: "الخرج: ملف صوتي بصوتك",
    soon: "قريباً", ready: "جاهزة", p1: "تحويل الكلام إلى نص عربي بدقة عالية، ثم تدقيق بشرياً.",
    p2: "ترجمة بجودة عالية تعتمد على التدقيق العربي والقاموس.", p3: "صوتك أنت بالإنجليزية، بنفس التوقيت.",
    engine_ok: "المحرك جاهز", engine_bad: "المحرك غير موجود", queued: "في الانتظار", running: "قيد التنفيذ", done: "اكتمل", error: "فشل",
    st_prepare: "تجهيز الصوت", st_transcribe: "التفريغ", st_repair: "البحث عن كلام مفقود", st_terms: "تصحيح المصطلحات", st_write: "كتابة الترجمة",
    retrans: "أعد التفريغ", retrans_confirm: "إعادة تفريغ الفيديو من الملف المحفوظ؟ تعديلاتك على الترجمة العربية تُحفظ كنسخة احتياطية، وتبقى الترجمة الإنجليزية والدبلجة كما هي.",
    bundle: "تنزيل كل شيء (ZIP)",
    open_audit: "فتح التدقيق", del: "حذف", eta: "المتبقي تقريباً", loading_model: "جارٍ تحميل النموذج", fixes: "تصحيح", subs: "ترجمة",
    audit_hint: "اضغط على الوقت للقفز إلى اللحظة. الكلمات الصفراء صححها القاموس تلقائياً، اضغط عليها للتراجع.",
    whisper_prompt: "علّم ويسبر مصطلحات القناة (يكتب Btrfs وsystemd بشكل صحيح)",
    suggest: "أضف إلى القاموس؟", terms_hint: "سطر لكل قاعدة: الخطأ = الصواب. تُطبَّق تلقائياً على كل فيديو.",
    language: "اللغة", theme: "المظهر", accent: "لون التمييز", follow: "تتبّع الترجمة أثناء التشغيل", overlay: "إظهار الترجمة فوق الفيديو",
    engine: "المحرك", uploading: "جارٍ الرفع", confirm_del: "حذف هذه المهمة وملفاتها؟", none: "لا توجد مهام بعد", took: "استغرق",
    revert: "تراجع", added: "أُضيفت القاعدة", failed: "تعذر الحفظ",
    preview_wait: "جارٍ تجهيز نسخة فيديو يقبلها المتصفح… الصوت يعمل الآن والصورة ستظهر تلقائياً.", preview_failed: "تعذر تجهيز معاينة الفيديو؛ الصوت والتدقيق يعملان بشكل طبيعي.",
    sub_style: "شكل الترجمة", st_size: "حجم الخط", st_bottom: "الارتفاع عن الأسفل", st_color: "اللون", st_weight: "سُمك الخط", st_shadow: "الظل",
    st_bg: "الخلفية", st_opacity: "شفافية الخلفية", st_reset: "الافتراضي", sh_none: "بدون", sh_soft: "ناعم", sh_strong: "قوي", sh_outline: "حدّ خارجي",
    bg_none: "بدون", bg_box: "مربع خلف النص", bg_bar: "شريط كامل", w_normal: "عادي", w_semi: "متوسط", w_bold: "عريض", w_black: "عريض جداً", sample: "نص تجريبي للترجمة",
    models: "النماذج", model_dirs: "مجلدات النماذج (مجلد في كل سطر)", scan: "فحص", scan_hint: "يبحث Sawtak عن النماذج في هذه المجلدات فقط؛ لا ينسخ ولا يحمّل شيئاً.",
    m_speech: "نموذج التفريغ الصوتي", m_vad: "نموذج كشف الكلام", m_llm: "نموذج الترجمة (المرحلة ٢)", m_auto: "تلقائي", m_none: "لا توجد نماذج: أضف مجلداً ثم اضغط فحص",
    lic_verified: "رخصة موثّقة", lic_declared: "الرخصة مذكورة في الملف", lic_unverified: "رخصة غير موثّقة", lic_custom: "شروط خاصة",
    confirm_unverified: "هذا النموذج رخصته غير موثّقة عندنا. تأكد من صفحة النموذج قبل استخدامه في قناة مربحة. هل تريد استخدامه؟",
    confirm_custom: "هذا النموذج له شروط ترخيص خاصة (ليست Apache/MIT). اقرأها قبل النشر التجاري. هل تريد استخدامه؟", model_label: "النموذج",
    files: "الملفات", where: "مكان الحفظ على الجهاز", copy: "نسخ", disk: "المساحة", used_by: "يستخدمها Sawtak", free_of: "متاحة من",
    pin: "تثبيت", unpin: "إلغاء التثبيت", pinned: "مثبّتة", g_audio: "الصوت المؤقت", g_preview: "معاينة الفيديو", g_media: "الملف الأصلي", g_keep: "الترجمات والحالة",
    clean: "تنظيف", c_failed: "المهام الفاشلة", c_old: "المهام الأقدم من (أيام)", c_temp: "الملفات المؤقتة (الصوت)", c_orig: "الملفات الأصلية والمعاينات (تبقى الترجمات)",
    c_none: "لا شيء للحذف بهذه الاختيارات", c_will: "سيُحذف", c_jobs: "مهمة", c_files: "ملف", c_run: "نفّذ التنظيف", c_freed: "تم تحرير", c_safe: "المهام المثبّتة وقيد التنفيذ لا تُمس أبداً.",
    auto: "تلقائي", a_days: "حذف المهام المنتهية الأقدم من (أيام، 0 = أبداً)", a_audio: "احذف الصوت المؤقت بعد انتهاء كل مهمة", a_export: "انسخ كل ترجمة منتهية إلى مجلد (اتركه فارغاً للإيقاف)",
    del_confirm_sz: "حذف المهمة وكل ملفاتها؟", no_media: "الملف الأصلي محذوف؛ التدقيق والتحرير يعملان بدون فيديو.", trimmed: "تم الحذف",
    glossary: "المصطلحات الإنجليزية", gloss_hint: "سطر لكل مصطلح: العربي كما يُنطق = الإنجليزي الصحيح. يُرسَل للمترجم فقط ما يظهر في الجزء الذي يترجمه.",
    voice_join: "طريقة النطق", join_sent: "جمل كاملة (طبيعي أكثر)", join_line: "سطراً سطراً", voice_temp: "ثبات الصوت واللكنة (أقل = أثبت)",
    voice_dtype: "دقة الحساب (bfloat16 قد يكون أسرع)", voice_batch: "عدد الجمل في الدفعة الواحدة",
    voice_reading: "جارٍ قراءة العينة…",
    review_en: "راجع وعدّل الإنجليزية", en_bad: "سطر يحتاج مراجعتك", dub: "ابدأ الدبلجة بصوتك", redub: "أعد الدبلجة", dub_changed: "أعد الدبلجة للسطور المتغيّرة فقط", dub_rebuild: "أعد بناء الصوت (بدون نطق جديد)", dub_all: "أعد دبلجة كل شيء", dub_all_confirm: "سيُنطق كل سطر من جديد، وقد يستغرق ذلك ساعات. متأكد؟", lines_changed: "سطر يحتاج نطقاً جديداً", speak_again: "انطق هذا السطر مرة أخرى (بنفس النص)", dub_now: "دبلج الآن", dub_started: "بدأت الدبلجة", runs_title: "سجل التشغيلات", runs_hint: "كل مرحلة منتهية تُسجَّل هنا مع الوقت والإعدادات وما تغيّر عن المرة السابقة.", runs_none: "لا توجد تشغيلات بعد.", dub_title: "الدبلجة بصوتك",
    voice_box: "إعداد صوتك", voice_ok: "عينة صوتك جاهزة", voice_none: "لا توجد عينة صوت بعد: ارفع تسجيلاً إنجليزياً لصوتك (10 إلى 20 ثانية، نظيفاً)", voice_upload: "ارفع عينة صوتك",
    voice_text: "ما يُقال بالضبط في العينة (بالإنجليزية)", voice_py: "بايثون بيئة الصوت (فيها PyTorch)", voice_model: "مجلد نموذج الصوت", voice_bg: "بقاء الصوت الأصلي تحت الدبلجة (%)", voice_keep: "وقفات الأصل الأطول من هذا تبقى كما هي (مقدمة، جنجل؛ ثوانٍ)", voice_min: "أبطأ سرعة لسطر قصير (١ = بلا إبطاء)", voice_early: "أقصى بدء مبكر لسدّ الصمت (ثوانٍ، ٠ = بالضبط)", voice_keep: "Keep pauses longer than this exactly (intro, jingle; seconds)", voice_min: "Slowest speed for a short line (1 = never slow)", voice_early: "Start a line early to close silence, at most (seconds, 0 = exact)", voice_speed: "أقصى تسريع لجملة طويلة",
sync_title: "تقرير التوقيت", sync_pieces: "قطعة تحتاج نظرة", sync_ok: "كل القطع في مكانها", sync_end: "نهاية الدبلجة", sync_video: "نهاية الفيديو", sync_late: "متأخرة", sync_early: "مبكرة", sync_long: "أطول من اللازم", sync_slow: "مبطّأة كثيراً", sync_gap: "صمت بعدها", sync_fit: "الإنجليزية تتسع لنحو", sync_has: "فيها", sync_hint: "اختصر الجملة الطويلة في «راجع وعدّل الإنجليزية» ثم أعد دبلجة المتغيّر فقط.",
    voice_missing: "ينقص", dub_loading: "تحميل نموذج الصوت", dub_assembling: "تركيب الصوت", dub_wav: "تنزيل الصوت (WAV)", dub_mp4: "تنزيل الفيديو مدبلجاً", dub_none: "لا توجد ترجمة إنجليزية بعد: أنهِ المرحلة 2 أولاً", dub_slow: "على لوحتك قد تأخذ الدبلجة وقتاً طويلاً (عدة أضعاف مدة الكلام).",
    translate: "ترجم إلى الإنجليزية", retranslate: "أعد الترجمة", download_en: "تنزيل SRT إنجليزي", desc_label: "وصف قصير للفيديو (يساعد المترجم)", desc_ph: "مثال: مراجعة نظام فيدورا ٤٤ وركستيشن على Orange Pi",
    en_loading: "جارٍ تحميل نموذج الترجمة", en_flag: "سطر يحتاج مراجعتك (اضغط لعرضها)", next_bad: "السطر التالي للمراجعة", srt_to2: "ملف عربي: انتقلنا إلى المرحلة ٢ للترجمة.", srt_to3: "ملف إنجليزي: انتقلنا إلى المرحلة ٣ للدبلجة.", drop3_title: "عندك ترجمة إنجليزية جاهزة؟ اسحب ملف SRT هنا", drop3_sub: "تُنطق بصوتك مباشرة، بدون فيديو · الصوت الإنجليزي فقط (النموذج الحالي لا ينطق العربية)", gap_title: "كلام ربما لم يُكتب", gap_listen: "اسمع من جديد", gap_add: "أضف سطراً هنا", gap_none: "لم يُسمع شيء هنا (ربما موسيقى)", gap_play: "شغّل هذا الجزء", t_add: "＋ سطر عند المؤشر", t_undo: "↶ تراجع", t_import: "⬆ استيراد SRT", t_shift: "إزاحة التوقيت…", t_apply: "طبّق", t_shift_hint: "ثواني (سالب = أبكر). يمكن إزاحة كل الأسطر أو من السطر الحالي إلى النهاية.", t_all: "كل الأسطر", t_from: "من السطر الحالي إلى النهاية", tl_start: "بداية", tl_end: "نهاية", tl_now_start: "ابدأ عند المؤشر", tl_now_end: "انتهِ عند المؤشر", tl_add: "سطر جديد بعد هذا", tl_split: "قسّم عند المؤشر في النص (أو عند وقت التشغيل)", tl_merge: "ادمج مع التالي", tl_up: "بدّل النص مع السطر الأعلى", tl_down: "بدّل النص مع السطر الأسفل", tl_del: "احذف السطر", t_nothing: "لا شيء للتراجع عنه", t_split_bad: "ضع المؤشر داخل النص حيث تريد القسمة", t_import_confirm: "استبدال الأسطر الحالية بملف SRT هذا؟ تبقى نسخة احتياطية مما كان موجوداً.", t_imported: "تم الاستيراد", t_shift_bad: "اكتب عدداً من الثواني", auto_continue: "المتابعة تلقائياً", auto_off: "لا (أنا أبدأ كل مرحلة)", auto_translate: "من ١ إلى ٢ (الترجمة)", auto_dub: "كل المراحل حتى الدبلجة", auto_hint: "المرحلة التالية تبدأ وحدها عند انتهاء السابقة، ويمكنك إلغاء أي مرحلة. لا تتابع مرحلة ألغيتها. الدبلجة تستغرق ساعات.", beam: "دقة الاستماع (حجم البحث)", beam_hint: "٥ هو الأدق في اختبارنا (أخطاء أقل بنحو ٤ نقاط) ويكلّف نحو ٥٪ وقتاً إضافياً. ١ هو الأسرع.", lines_block: "عدد الأسطر في اللقطة", mode: "طريقة الترجمة", mode_sentences: "جمل كاملة (أدق في التوقيت)", mode_lines: "سطرًا بسطر", mode_hint: "جمل كاملة: يترجم النموذج الكلام فقرات متصلة ثم يوزّع الإنجليزية على توقيت العربية، فلا ينزلق النص عن مكانه. سطرًا بسطر: الطريقة القديمة.", voice_model_auto: "تلقائي", voice_model_hint: "الأكبر (1.7B) أجود صوتًا وأبطأ. تغيير النموذج يعيد نطق كل الأسطر مرة واحدة.", lines_hint: "السطر الأول والثاني متوازنان. اللقطة الأطول تتحول إلى لقطات. يُطبّق عند التنزيل، والمحفوظ كما هو.", timing: "توقيت الترجمة", timing_words: "من الكلمات (دقيق)", timing_classic: "الطريقة القديمة (أسرع قليلاً)", timing_hint: "الدقيق يضع كل سطر عند أول كلمة منطوقة، فلا تظهر الكلمات فوق المقدمة الموسيقية.", cancel_run: "إلغاء التشغيل", cancel_confirm: "إلغاء هذه المرحلة؟ يتوقف البرنامج الآن، وما تم حفظه يبقى (جمل الدبلجة المنطوقة تبقى محفوظة).", cancelled: "تم الإلغاء", voice_settings: "إعدادات الصوت والدبلجة", hear_again: "اسمع هذا السطر من جديد", translate_again: "ترجم هذا السطر من جديد", redo_hear: "اسمع من جديد", redo_translate: "ترجم من جديد", working: "جارٍ العمل… قد يستغرق دقيقة", sug_plain: "بدون فلتر الصمت", sug_hint: "بقاموس الأسماء", sug_again: "ترجمة جديدة", keep_mine: "أبقِ نصي", nothing_new: "لا اقتراح مختلف عن نصك", all_good: "لا شيء آخر للمراجعة", llm_args: "خيارات إضافية لـ llama-server", llm_args_hint: "الافتراضي: -ngl 0 و -np 1 (طلب واحد، ذاكرة أقل). المعالج فقط دائماً إلا إذا اخترت جهازاً بـ -dev.", llm_bin: "مسار llama-server (اختياري)", llm_url: "عنوان خادم نموذج جاهز (اختياري)", llm_url_hint: "اتركه فارغاً ليشغّل Sawtak خادم llama.cpp بنفسه بالنموذج المختار ويوقفه بعد الترجمة.",
    s2_title: "٢ · الترجمة الإنجليزية", drop2_title: "اسحب ملف SRT عربي هنا", drop2_sub: "أو اضغط للاختيار · أو استخدم ترجمة من المرحلة ١ أدناه", s3_title: "٣ · الدبلجة بصوتك",
    s3_note: "هذه المرحلة قيد العمل: ستأخذ نصاً إنجليزياً (أو SRT) وعينة من صوتك وتنتج ملفاً صوتياً بصوتك. سنبنيها بعد أن تثبت المرحلتان الأولى والثانية.",
    no_ar: "لا توجد ترجمات عربية بعد: ارفع ملف SRT عربياً أو أنهِ المرحلة ١ أولاً", src_srt: "ملف SRT مرفوع", src_asr: "من المرحلة ١",
    en_working: "النموذج يترجم أول دفعة (قد تستغرق دقيقة)", log: "السجل", log_empty: "السجل فارغ بعد",
    threads: "عدد أنوية المعالج", threads_hint: "الأنوية الأربعة الصغيرة أبطأ؛ جرّب 8 ثم 12 وقارن الوقت.", max_chars: "أقصى طول للسطر (حرف)", max_hint: "الأطول يُقسَّم تلقائياً للقراءة المريحة.", about: "تقريباً", cores_all: "كل الأنوية",
  },
  en: {
    brand: "Sawtak", dictionary: "Dictionary", settings: "Settings", back: "Back", save: "Save", saved: "Saved", download: "Download SRT",
    s1_title: "1 · Arabic subtitles", drop_title: "Drop a video or audio file here", drop_sub: "or click to choose · mp4 · mkv · wav · mp3 · m4a",
    stage1: "Arabic subtitles", stage2: "English subtitles", stage3: "Dub in your voice",
    in1: "In: any audio or video", out1: "Out: Arabic SRT file",
    in2: "In: any Arabic SRT file", out2: "Out: English SRT file",
    in3: "In: English text or SRT + a sample of your voice", out3: "Out: audio in your voice",
    soon: "Soon", ready: "Ready", p1: "Speech to accurate Arabic text, then a human audit.",
    p2: "High-quality translation built on your audited Arabic and dictionary.", p3: "Your own voice in English, in time with the video.",
    engine_ok: "Engine ready", engine_bad: "Engine not found", queued: "Waiting", running: "Running", done: "Done", error: "Failed",
    st_prepare: "Prepare audio", st_transcribe: "Transcribe", st_repair: "Check for missing speech", st_terms: "Fix terms", st_write: "Write subtitles",
    retrans: "Transcribe again", retrans_confirm: "Transcribe this video again from the saved file? Your Arabic edits are kept as a backup. The English and the dub stay as they are.",
    bundle: "Download everything (ZIP)",
    open_audit: "Open audit", del: "Delete", eta: "About", loading_model: "Loading the model", fixes: "fixes", subs: "subtitles",
    audit_hint: "Click a time to jump there. Yellow words were fixed by the dictionary: click one to undo it.",
    whisper_prompt: "Teach Whisper the channel vocabulary (spells Btrfs, systemd correctly)",
    suggest: "Add to the dictionary?", terms_hint: "One rule per line: wrong = right. Applied automatically to every video.",
    language: "Language", theme: "Theme", accent: "Accent colour", follow: "Follow the subtitles while playing", overlay: "Show subtitles over the video",
    engine: "Engine", uploading: "Uploading", confirm_del: "Delete this job and its files?", none: "No jobs yet", took: "took",
    revert: "Undo", added: "Rule added", failed: "Could not save",
    preview_wait: "Preparing a browser-friendly copy of the video… audio plays now, the picture will appear by itself.", preview_failed: "Could not prepare the video preview; audio and the audit work normally.",
    sub_style: "Subtitle look", st_size: "Text size", st_bottom: "Distance from bottom", st_color: "Colour", st_weight: "Weight", st_shadow: "Shadow",
    st_bg: "Background", st_opacity: "Background opacity", st_reset: "Reset", sh_none: "None", sh_soft: "Soft", sh_strong: "Strong", sh_outline: "Outline",
    bg_none: "None", bg_box: "Box behind text", bg_bar: "Full-width bar", w_normal: "Normal", w_semi: "Medium", w_bold: "Bold", w_black: "Extra bold", sample: "Sample subtitle text",
    models: "Models", model_dirs: "Model folders (one per line)", scan: "Scan", scan_hint: "Sawtak only looks in these folders; it never copies or downloads anything.",
    m_speech: "Transcription model", m_vad: "Voice detection model", m_llm: "Translation model (Stage 2)", m_auto: "Automatic", m_none: "No models found: add a folder and press Scan",
    lic_verified: "Licence verified", lic_declared: "Licence stated in file", lic_unverified: "Licence not verified", lic_custom: "Own terms",
    confirm_unverified: "This model's licence is not verified by us. Check its model page before using it on a monetized channel. Use it anyway?",
    confirm_custom: "This model has its own licence terms (not Apache/MIT). Read them before commercial use. Use it anyway?", model_label: "Model",
    files: "Files", where: "Where files are saved", copy: "Copy", disk: "Disk", used_by: "used by Sawtak", free_of: "free of",
    pin: "Pin", unpin: "Unpin", pinned: "Pinned", g_audio: "Temporary audio", g_preview: "Video preview", g_media: "Original file", g_keep: "Subtitles and state",
    clean: "Clean up", c_failed: "Failed jobs", c_old: "Jobs older than (days)", c_temp: "Temporary files (audio)", c_orig: "Originals and previews (subtitles stay)",
    c_none: "Nothing to delete with these choices", c_will: "Will remove", c_jobs: "job(s)", c_files: "file(s)", c_run: "Run cleanup", c_freed: "Freed", c_safe: "Pinned and running jobs are never touched.",
    auto: "Automatic", a_days: "Delete finished jobs older than (days, 0 = never)", a_audio: "Delete the temporary audio when a job finishes", a_export: "Copy every finished subtitle to a folder (leave empty to turn off)",
    del_confirm_sz: "Delete this job and all its files?", no_media: "The original file was removed; the audit and editing work without video.", trimmed: "Removed",
    glossary: "English terms", gloss_hint: "One per line: Arabic as spoken = the right English term. Only the terms that appear in the part being translated are sent to the model.",
    voice_join: "How it speaks", join_sent: "Whole sentences (more natural)", join_line: "One line at a time", voice_temp: "Voice steadiness (lower = steadier accent)",
    voice_dtype: "Number precision (bfloat16 may be faster)", voice_batch: "Lines spoken together",
    voice_reading: "Reading your sample…",
    review_en: "Review and edit the English", en_bad: "line(s) need your attention", dub: "Dub in my voice", redub: "Dub again", dub_changed: "Dub again: changed lines only", dub_rebuild: "Rebuild the audio (nothing new to speak)", dub_all: "Dub everything again", dub_all_confirm: "Every line will be spoken again. This can take hours. Sure?", lines_changed: "line(s) need new speech", speak_again: "Speak this line again (same words)", dub_now: "Dub now", dub_started: "Dubbing started", runs_title: "Run history", runs_hint: "Every finished stage is recorded with its time, settings and what changed since the run before.", runs_none: "No runs yet.", dub_title: "Dub in your voice",
    voice_box: "Your voice", voice_ok: "Your voice sample is ready", voice_none: "No voice sample yet: upload an English recording of your voice (10 to 20 seconds, clean)", voice_upload: "Upload your voice sample",
    voice_text: "Exactly what is said in the sample (English)", voice_py: "Python of the voice environment (has PyTorch)", voice_model: "Voice model folder", voice_bg: "Original sound kept under the dub (%)", voice_speed: "Most a long line may be sped up",
sync_title: "Timing report", sync_pieces: "pieces to check", sync_ok: "every piece is in place", sync_end: "Dub ends", sync_video: "video ends", sync_late: "late", sync_early: "early", sync_long: "too long for its slot", sync_slow: "slowed too much", sync_gap: "silence after it", sync_fit: "English that fits ≈", sync_has: "now", sync_hint: "Shorten the long ones in Review and edit the English, then dub again: only the changed pieces are spoken.",
    voice_missing: "Missing", dub_loading: "Loading the voice model", dub_assembling: "Putting the audio together", dub_wav: "Download audio (WAV)", dub_mp4: "Download dubbed video", dub_none: "No English subtitles yet: finish stage 2 first", dub_slow: "On your board, dubbing can take a long time (several times the length of the speech).",
    translate: "Translate to English", retranslate: "Translate again", download_en: "Download English SRT", desc_label: "A short description of the video (helps the translator)", desc_ph: "e.g. Review of Fedora 44 Workstation on the Orange Pi",
    en_loading: "Loading the translation model", en_flag: "line(s) need your review (click to see them)", next_bad: "Next line to check", srt_to2: "Arabic file: moved to stage 2 so you can translate it.", srt_to3: "English file: moved to stage 3 so you can dub it.", drop3_title: "Have English subtitles? Drop the SRT here", drop3_sub: "They are spoken in your voice, no video needed · English only (the current voice model does not speak Arabic)", gap_title: "Possible missing speech", gap_listen: "Listen again", gap_add: "Add a line here", gap_none: "Nothing heard here (maybe music)", gap_play: "Play this part", t_add: "＋ Line at playhead", t_undo: "↶ Undo", t_import: "⬆ Import SRT", t_shift: "Shift times…", t_apply: "Apply", t_shift_hint: "Seconds (negative = earlier). Shift every line, or from the current line to the end.", t_all: "All lines", t_from: "From the current line down", tl_start: "Start", tl_end: "End", tl_now_start: "Start at playhead", tl_now_end: "End at playhead", tl_add: "New line after this one", tl_split: "Split at the cursor in the text (or at the playing time)", tl_merge: "Merge with the next line", tl_up: "Swap text with the line above", tl_down: "Swap text with the line below", tl_del: "Delete this line", t_nothing: "Nothing to undo", t_split_bad: "Put the cursor in the text where you want to split", t_import_confirm: "Replace the current lines with this SRT file? What is there now is kept as a backup.", t_imported: "Imported", t_shift_bad: "Type a number of seconds", auto_continue: "Continue by itself", auto_off: "No (I start each stage)", auto_translate: "Stage 1 → 2 (translate)", auto_dub: "All stages up to the dub", auto_hint: "The next stage starts when the one before ends. You can cancel any stage; a cancelled stage never continues. The dub takes hours.", beam: "Listening care (beam size)", beam_hint: "5 was the most accurate in our test (about 4 points fewer wrong words) for about 5% more time. 1 is the fastest.", lines_block: "Lines per subtitle block", mode: "How to translate", mode_sentences: "Whole sentences (best timing)", mode_lines: "Line by line", mode_hint: "Whole sentences: the model translates connected passages, then Sawtak lays the English back onto the Arabic timing, so text cannot slide out of place. Line by line: the older way.", voice_model_auto: "Automatic", voice_model_hint: "The bigger one (1.7B) sounds better and is slower. Changing the model re-speaks every line once.", lines_hint: "Lines are balanced and cut at commas and pauses. Longer text becomes more blocks. Applied when you download; what is stored stays one text.", timing: "Subtitle timing", timing_words: "From the words (exact)", timing_classic: "Classic (a little faster)", timing_hint: "Exact puts each line at its first spoken word, so words never appear over a jingle or a pause.", cancel_run: "Cancel this run", cancel_confirm: "Cancel this stage? The program stops now. What is already saved stays (dub sentences already spoken are kept).", cancelled: "Cancelled", voice_settings: "Voice and dub settings", hear_again: "Listen to this line again", translate_again: "Translate this line again", redo_hear: "Listen again", redo_translate: "Translate again", working: "Working… this can take a minute", sug_plain: "no silence filter", sug_hint: "with your vocabulary", sug_again: "new translation", keep_mine: "Keep mine", nothing_new: "Nothing different from your text", all_good: "Nothing left to check", llm_args: "Extra llama-server options", llm_args_hint: "Default: -ngl 0 and -np 1 (one request, less RAM). CPU only unless you choose a device with -dev.", llm_bin: "Path of llama-server (optional)", llm_url: "Address of a running model server (optional)", llm_url_hint: "Leave empty and Sawtak starts llama.cpp itself with the chosen model, then stops it after translating.",
    s2_title: "2 · English subtitles", drop2_title: "Drop an Arabic SRT file here", drop2_sub: "or click to choose · or use a stage 1 result below", s3_title: "3 · Dub in your voice",
    s3_note: "This stage is being worked on: it will take English text (or an SRT) and a sample of your voice and produce audio in your voice. We build it once stages 1 and 2 are proven.",
    no_ar: "No Arabic subtitles yet: upload an Arabic SRT file or finish stage 1 first", src_srt: "Uploaded SRT", src_asr: "From stage 1",
    en_working: "The model is translating the first batch (can take a minute)", log: "Log", log_empty: "The log is empty so far",
    threads: "CPU cores to use", threads_hint: "The 4 small cores are slower: try 8, then 12, and compare the time.", max_chars: "Longest line (characters)", max_hint: "Longer ones are split automatically for easy reading.", about: "about", cores_all: "all cores",
  },
};

// ---------------------------------------------------------------- tiny helpers
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat().filter((x) => x != null && x !== false)) e.append(k instanceof Node ? k : document.createTextNode(k));
  return e;
};
const store = {
  get(k, d) { try { const v = localStorage.getItem("sawtak." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("sawtak." + k, JSON.stringify(v)); } catch { /* private mode: fine */ } },
};
const prefs = { lang: store.get("lang", "ar"), theme: store.get("theme", "mocha"), accent: store.get("accent", "mauve"),
  follow: store.get("follow", true), overlay: store.get("overlay", true) };
const tr = (k) => (T[prefs.lang] && T[prefs.lang][k]) || T.en[k] || k;
const fmtTime = (s) => { s = Math.max(0, s); const m = Math.floor(s / 60); return `${m}:${(s - m * 60).toFixed(1).padStart(4, "0")}`; };
const fmtClock = (s) => { s = Math.max(0, Math.floor(s)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60; return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0"); };
// a live timer: `since` = when the stage started and `now` = the board's clock at that moment
const clock = (since, now) => since ? el("span", { class: "clock", "data-since": String(since), "data-skew": String(now ? now - Date.now() / 1000 : 0) }, fmtClock(now ? now - since : 0)) : null;
setInterval(() => document.querySelectorAll(".clock").forEach((c) => { c.textContent = fmtClock(Date.now() / 1000 + Number(c.dataset.skew) - Number(c.dataset.since)); }), 500);
const fmtEta = (s) => { s = Math.round(s); return s >= 60 ? `${Math.floor(s / 60)} ${prefs.lang === "ar" ? "د" : "m"} ${s % 60} ${prefs.lang === "ar" ? "ث" : "s"}` : `${s} ${prefs.lang === "ar" ? "ث" : "s"}`; };
let toastTimer;
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("show"), 2600); }
async function api(path, opts) {
  const r = await fetch(path, opts);
  const data = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.error) || r.statusText);
  return data;
}

// ---------------------------------------------------------------- theme and language
function applyTheme() {
  const th = THEMES[prefs.theme] || THEMES.mocha, r = document.documentElement.style;
  const map = { base: th.base, mantle: th.mantle, crust: th.crust, s0: th.s0, s1: th.s1, s2: th.s2, o0: th.o0, text: th.text, sub: th.sub };
  for (const [k, v] of Object.entries(map)) r.setProperty("--" + k, v);
  const acc = th.acc[prefs.accent] || th.acc.mauve;
  r.setProperty("--accent", acc);
  r.setProperty("--on-accent", th.dark ? "#11111b" : "#ffffff");
  r.setProperty("--red", th.acc.red); r.setProperty("--green", th.acc.green); r.setProperty("--yellow", th.acc.yellow);
  document.documentElement.style.colorScheme = th.dark ? "dark" : "light";
}
function applyLang() {
  const h = document.documentElement;
  h.lang = prefs.lang; h.dir = prefs.lang === "ar" ? "rtl" : "ltr";
  document.querySelectorAll("[data-t]").forEach((n) => (n.textContent = tr(n.dataset.t)));
  document.title = prefs.lang === "ar" ? "صوتك · Sawtak" : "Sawtak · صوتك";
  renderStages(); renderEngine(); renderStagePanel(); renderSettings(); if (storageInfo) renderFiles();
  if (typeof fillShiftScope === "function") fillShiftScope();
}

// ---------------------------------------------------------------- drawers and sheets (all animated)
const drawers = { settings: $("#drawer-settings"), terms: $("#drawer-terms"), gloss: $("#drawer-gloss"), log: $("#drawer-log"), files: $("#drawer-files") };
function openDrawer(name) {
  Object.entries(drawers).forEach(([k, d]) => { const on = k === name; d.classList.toggle("open", on); d.setAttribute("aria-hidden", String(!on)); });
  $("#scrim").classList.add("open");
}
function closeDrawers() {
  clearInterval(logTimer); logJob = null;
  Object.values(drawers).forEach((d) => { d.classList.remove("open"); d.setAttribute("aria-hidden", "true"); });
  $("#scrim").classList.remove("open");
}
$("#btn-settings").onclick = () => openDrawer("settings");
$("#btn-files").onclick = () => { openDrawer("files"); loadFiles(); };
$("#btn-terms").onclick = async () => { openDrawer("terms"); try { $("#terms-text").value = await api("/api/terms"); } catch (e) { toast(e.message); } };
$("#btn-gloss").onclick = async () => { openDrawer("gloss"); try { $("#gloss-text").value = await api("/api/glossary"); } catch (e) { toast(e.message); } };
$("#gloss-save").onclick = async () => {
  try { await api("/api/glossary", { method: "PUT", body: $("#gloss-text").value }); const ok = $("#gloss-ok"); ok.hidden = false; setTimeout(() => (ok.hidden = true), 1800); }
  catch (e) { toast(tr("failed") + ": " + e.message); }
};
$("#scrim").onclick = closeDrawers;
document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = closeDrawers));
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeDrawers(); closeAudit(); } });
$("#terms-save").onclick = async () => {
  try { await api("/api/terms", { method: "PUT", body: $("#terms-text").value }); const ok = $("#terms-ok"); ok.hidden = false; setTimeout(() => (ok.hidden = true), 1800); }
  catch (e) { toast(tr("failed") + ": " + e.message); }
};

// ---------------------------------------------------------------- live log of a job (what is going on, for testing)
let logTimer = null, logJob = null;
async function refreshLog() {
  if (!logJob) return;
  try {
    const r = await fetch(`/api/jobs/${logJob.id}/log?tail=400`); const text = await r.text();
    const box = $("#log-text"), atEnd = box.scrollTop + box.clientHeight >= box.scrollHeight - 40;
    box.textContent = text || tr("log_empty"); if (atEnd) box.scrollTop = box.scrollHeight;
  } catch { /* server restarting */ }
}
function openLog(j) {
  logJob = j; $("#log-title").textContent = tr("log") + " · " + j.name; openDrawer("log");
  refreshLog(); clearInterval(logTimer); logTimer = setInterval(refreshLog, 2000);
}

function renderSettings() {
  const body = $("#settings-body"); body.replaceChildren();
  const sel = (label, value, opts, onchange) => el("div", { class: "field" }, el("label", {}, label),
    el("select", { onchange: (e) => onchange(e.target.value) }, opts.map(([v, t]) => el("option", { value: v, selected: v === value }, t))));
  body.append(
    sel(tr("language"), prefs.lang, [["ar", "العربية"], ["en", "English"]], (v) => { prefs.lang = v; store.set("lang", v); applyLang(); }),
    sel(tr("theme"), prefs.theme, [["mocha", "Catppuccin Mocha"], ["macchiato", "Catppuccin Macchiato"], ["frappe", "Catppuccin Frappé"], ["latte", "Catppuccin Latte"], ["amoled", "AMOLED"], ["nile", "Nile"]],
      (v) => { prefs.theme = v; store.set("theme", v); applyTheme(); renderSettings(); }),
  );
  const th = THEMES[prefs.theme];
  const sw = el("div", { class: "swatches" }, ACCENTS.map((n) => el("button", { class: "sw" + (n === prefs.accent ? " on" : ""), title: n, style: `background:${th.acc[n]}`,
    onclick: () => { prefs.accent = n; store.set("accent", n); applyTheme(); renderSettings(); } })));
  body.append(el("div", { class: "field" }, el("label", {}, tr("accent")), sw));
  const check = (label, key) => el("label", { class: "row" }, el("input", { type: "checkbox", checked: prefs[key], onchange: (e) => { prefs[key] = e.target.checked; store.set(key, prefs[key]); updateOverlay(); } }), label);
  body.append(check(tr("follow"), "follow"), check(tr("overlay"), "overlay"));
  if (info && info.settings) {
    const cpus = info.cpus || 8;
    const threadOpts = Array.from({ length: cpus }, (_, i) => [String(i + 1), i + 1 === cpus ? `${i + 1} (${tr("cores_all")})` : String(i + 1)]);
    const saveSetting = async (k, v) => { try { info.settings = await api("/api/settings", { method: "PUT", body: JSON.stringify({ [k]: Number(v) }) }); toast(tr("saved")); } catch (e) { toast(tr("failed")); } };
    const f1 = sel(tr("threads"), String(info.settings.threads), threadOpts, (v) => saveSetting("threads", v));
    f1.append(el("div", { class: "hint" }, tr("threads_hint")));
    const f2 = el("div", { class: "field" }, el("label", {}, tr("max_chars")),
      el("input", { type: "number", min: "20", max: "120", value: String(info.settings.max_chars), class: "num", onchange: (e) => saveSetting("max_chars", e.target.value) }),
      el("div", { class: "hint" }, tr("max_hint")));
    const fL = el("div", { class: "field" }, el("label", {}, tr("lines_block")),
      el("select", { onchange: (e) => saveSetting("lines_per_block", e.target.value) },
        [1, 2, 3].map((v) => el("option", { value: v, selected: Number(info.settings.lines_per_block || 2) === v }, String(v)))),
      el("div", { class: "hint" }, tr("lines_hint")));
    const fM = el("div", { class: "field" }, el("label", {}, tr("mode")),
      el("select", { onchange: (e) => saveSetting("translate_mode", e.target.value) },
        [["sentences", tr("mode_sentences")], ["lines", tr("mode_lines")]].map(([v, t]) => el("option", { value: v, selected: (info.settings.translate_mode || "sentences") === v }, t))),
      el("div", { class: "hint" }, tr("mode_hint")));
    const f3 = el("div", { class: "field" }, el("label", {}, tr("llm_url")),
      el("input", { type: "text", class: "num mono", dir: "ltr", placeholder: "http://127.0.0.1:8081", value: info.settings.llm_url || "",
        onchange: async (e) => { try { await putSettings({ llm_url: e.target.value.trim() }); toast(tr("saved")); } catch { toast(tr("failed")); } } }),
      el("div", { class: "hint" }, tr("llm_url_hint")));
    const f4 = el("div", { class: "field" }, el("label", {}, tr("llm_bin")),
      el("input", { type: "text", class: "num mono", dir: "ltr", placeholder: "/path/to/llama-server", value: info.settings.llm_bin || "",
        onchange: async (e) => { try { await putSettings({ llm_bin: e.target.value.trim() }); toast(tr("saved")); } catch { toast(tr("failed")); } } }));
    const f5 = el("div", { class: "field" }, el("label", {}, tr("llm_args")),
      el("input", { type: "text", class: "num mono", dir: "ltr", value: info.settings.llm_args ?? "",
        onchange: async (e) => { try { await putSettings({ llm_args: e.target.value.trim() }); toast(tr("saved")); } catch { toast(tr("failed")); } } }),
      el("div", { class: "hint" }, tr("llm_args_hint")));
    const f6 = el("label", { class: "row" }, el("input", { type: "checkbox", checked: info.settings.whisper_prompt !== false,
      onchange: async (e) => { try { await putSettings({ whisper_prompt: e.target.checked }); toast(tr("saved")); } catch { toast(tr("failed")); } } }), tr("whisper_prompt"));
    const fT = el("div", { class: "field" }, el("label", {}, tr("timing")),
      el("select", { onchange: async (e) => { try { await putSettings({ timing: e.target.value }); toast(tr("saved")); } catch { toast(tr("failed")); } } },
        [["words", tr("timing_words")], ["classic", tr("timing_classic")]].map(([v, t]) => el("option", { value: v, selected: (info.settings.timing || "words") === v }, t))),
      el("div", { class: "hint" }, tr("timing_hint")));
    const fA = el("div", { class: "field" }, el("label", {}, tr("auto_continue")),
      el("select", { onchange: async (e) => { try { await putSettings({ auto_continue: e.target.value }); toast(tr("saved")); } catch { toast(tr("failed")); } } },
        [["off", tr("auto_off")], ["translate", tr("auto_translate")], ["dub", tr("auto_dub")]].map(([v, t]) => el("option", { value: v, selected: (info.settings.auto_continue || "off") === v }, t))),
      el("div", { class: "hint" }, tr("auto_hint")));
    const fB = el("div", { class: "field" }, el("label", {}, tr("beam")),
      el("select", { onchange: async (e) => { try { await putSettings({ beam_size: Number(e.target.value) }); toast(tr("saved")); } catch { toast(tr("failed")); } } },
        [1, 2, 3, 5, 8].map((v) => el("option", { value: v, selected: Number(info.settings.beam_size || 5) === v }, String(v)))),
      el("div", { class: "hint" }, tr("beam_hint")));
    body.append(f1, fA, fB, fT, f2, fL, fM, f6, f4, f5, f3);
  }
  renderModelSettings(body);
  if (info && info.engines) {
    const g = info.engines;
    body.append(el("div", { class: "field" }, el("label", {}, tr("engine")),
      el("div", { class: "hint mono", dir: "ltr" }, g.ok ? `${g.whisper_bin}\n${g.whisper_model}\nVAD: ${g.vad_model || "—"}\nthreads: ${g.threads}` : g.error)));
  }
  const hist = el("details", { class: "field runs" }, el("summary", {}, tr("runs_title")), el("div", { class: "hint" }, tr("runs_hint")));
  hist.addEventListener("toggle", async () => {
    if (!hist.open || hist.dataset.done) return; hist.dataset.done = "1";
    try {
      const { runs } = await api("/api/runs");
      const clock = (x) => fmtClock(x);
      const rows = runs.slice().reverse().slice(0, 30).map((r) => el("div", { class: "run", dir: "ltr" },
        el("b", {}, `${r.stage} · ${clock(r.seconds)} / ${clock(r.audio_seconds)}`),
        el("span", {}, `${r.speed ?? "-"}x${r.delta != null ? ` (${r.delta > 0 ? "+" : ""}${r.delta}%)` : ""}${r.bench ? " · bench" : ""}`),
        ...r.changed.map((c) => el("div", { class: "hint mono" }, c))));
      hist.append(...(rows.length ? rows : [el("div", { class: "hint" }, tr("runs_none"))]));
    } catch (e) { hist.append(el("div", { class: "hint" }, e.message)); }
  });
  body.append(hist);
}


// ---------------------------------------------------------------- files: where they live, keep, remove, clean up
let storageInfo = null, cleanRules = { failed: false, older_than_days: 0, temp: false, originals: false }, cleanPlan = null;
const fmtBytes = (b) => (b < 1024 ** 2 ? Math.max(1, Math.round(b / 1024)) + " KB" : b < 1024 ** 3 ? (b / 1024 ** 2).toFixed(1) + " MB" : (b / 1024 ** 3).toFixed(2) + " GB");
async function loadFiles() { try { storageInfo = await api("/api/storage"); } catch (e) { toast(e.message); return; } renderFiles(); previewClean(); }
async function postJson(path, data) { return api(path, { method: "POST", body: JSON.stringify(data) }); }
async function previewClean() {
  const any = cleanRules.failed || cleanRules.temp || cleanRules.originals || cleanRules.older_than_days > 0;
  cleanPlan = any ? await postJson("/api/cleanup", { ...cleanRules, dry_run: true }).catch(() => null) : null;
  renderCleanSummary();
}
function renderCleanSummary() {
  const box = $("#clean-summary"); if (!box) return;
  box.replaceChildren();
  const p = cleanPlan, n = p ? p.delete_jobs.length + p.delete_files.length : 0;
  box.append(el("div", { class: "hint" }, n ? `${tr("c_will")}: ${p.delete_jobs.length} ${tr("c_jobs")} + ${p.delete_files.length} ${tr("c_files")} · ${fmtBytes(p.bytes)}` : tr("c_none")));
  if (n) {
    box.append(el("ul", { class: "plan" }, [...p.delete_jobs.map((j) => el("li", {}, `${j.name} · ${fmtBytes(j.size)}`)),
      ...p.delete_files.map((f) => el("li", {}, `${f.name} · ${f.file} · ${fmtBytes(f.size)}`))].slice(0, 12)));
    box.append(el("button", { class: "btn primary", onclick: async () => {
      const r = await postJson("/api/cleanup", cleanRules).catch((e) => { toast(e.message); return null; });
      if (r) { toast(`${tr("c_freed")} ${fmtBytes(r.freed)}`); await loadJobs(); await loadFiles(); }
    } }, tr("c_run")));
  }
}
function renderFiles() {
  const body = $("#files-body"); if (!body || !storageInfo) return;
  const s = storageInfo; body.replaceChildren();
  const pct = Math.min(100, (s.total / Math.max(s.disk_total, 1)) * 100);
  body.append(
    el("div", { class: "field" }, el("label", {}, tr("where")),
      el("div", { class: "row" }, el("code", { class: "path", dir: "ltr" }, s.home),
        el("button", { class: "btn", onclick: () => { navigator.clipboard && navigator.clipboard.writeText(s.home); toast(tr("saved")); } }, tr("copy")))),
    el("div", { class: "field" }, el("label", {}, tr("disk")),
      el("div", { class: "bar" }, el("i", { style: `width:${Math.max(pct, 1)}%` })),
      el("div", { class: "hint" }, `${fmtBytes(s.total)} ${tr("used_by")} · ${fmtBytes(s.disk_free)} ${tr("free_of")} ${fmtBytes(s.disk_total)}`)),
  );
  const list = el("div", { class: "joblist" });
  if (!s.jobs.length) list.append(el("div", { class: "hint" }, tr("none")));
  for (const j of s.jobs) {
    const done = j.status === "done" || j.status === "error";
    const by = {}; j.files.forEach((f) => (by[f.group] = (by[f.group] || 0) + f.size));
    const trimBtn = (g) => by[g] ? el("button", { class: "btn small", title: tr("del"), onclick: async () => {
      try { const r = await postJson(`/api/jobs/${j.id}/trim`, { what: [g] }); toast(`${tr("trimmed")} ${fmtBytes(r.freed)}`); await loadFiles(); loadJobs(); } catch (e) { toast(e.message); }
    } }, `${tr("g_" + g)} · ${fmtBytes(by[g])} ✕`) : null;
    list.append(el("div", { class: "fjob" + (j.pinned ? " pinned" : "") },
      el("div", { class: "row between" }, el("b", { class: "fname" }, j.name), el("span", { class: "pill" }, fmtBytes(j.size))),
      el("div", { class: "hint" }, `${new Date(j.created * 1000).toLocaleString(prefs.lang === "ar" ? "ar-EG" : undefined)} · ${tr(j.status === "done" ? "done" : j.status === "error" ? "error" : j.status)}`),
      el("div", { class: "row wrap" },
        el("button", { class: "btn small" + (j.pinned ? " primary" : ""), onclick: async () => { await postJson(`/api/jobs/${j.id}/pin`, { pinned: !j.pinned }); loadFiles(); } }, (j.pinned ? "📌 " + tr("unpin") : "📌 " + tr("pin"))),
        done ? [trimBtn("audio"), trimBtn("preview"), trimBtn("media")] : null,
        el("button", { class: "btn small danger", onclick: async () => { if (!confirm(tr("del_confirm_sz"))) return; await removeJob(j.id, true); loadFiles(); } }, tr("del"))),
    ));
  }
  body.append(list);
  const chk = (label, key) => el("label", { class: "row" }, el("input", { type: "checkbox", checked: cleanRules[key], onchange: (e) => { cleanRules[key] = e.target.checked; previewClean(); } }), label);
  body.append(el("div", { class: "field" }, el("h4", {}, tr("clean")),
    chk(tr("c_failed"), "failed"), chk(tr("c_temp"), "temp"), chk(tr("c_orig"), "originals"),
    el("label", { class: "row" }, tr("c_old"), el("input", { type: "number", min: "0", max: "3650", class: "num short", value: String(cleanRules.older_than_days || 0),
      onchange: (e) => { cleanRules.older_than_days = Math.max(0, parseInt(e.target.value || "0", 10)); previewClean(); } })),
    el("div", { class: "hint" }, tr("c_safe")), el("div", { id: "clean-summary" })));
  const st = info.settings || {};
  const put = async (patch) => { try { await putSettings(patch); toast(tr("saved")); } catch (e) { toast(tr("failed")); } };
  body.append(el("div", { class: "field" }, el("h4", {}, tr("auto")),
    el("label", { class: "row" }, el("input", { type: "checkbox", checked: !!st.auto_delete_audio, onchange: (e) => put({ auto_delete_audio: e.target.checked }) }), tr("a_audio")),
    el("label", {}, tr("a_days")), el("input", { type: "number", min: "0", max: "3650", class: "num", value: String(st.auto_clean_days || 0), onchange: (e) => put({ auto_clean_days: Number(e.target.value) }) }),
    el("label", {}, tr("a_export")), el("input", { type: "text", class: "num mono", dir: "ltr", placeholder: "/path/to/subtitles", value: st.export_dir || "", onchange: (e) => put({ export_dir: e.target.value.trim() }) })));
  renderCleanSummary();
}

// ---------------------------------------------------------------- models: folders, choices, licence badges
let modelsInfo = null;
const LIC_CLASS = { verified: "ok", declared: "ok", unverified: "warn", custom: "bad" };
const sizeGiB = (b) => (b / 2 ** 30).toFixed(b < 2 ** 30 ? 2 : 1) + " GiB";
const modelByPath = (p) => modelsInfo && modelsInfo.models.find((m) => m.path === p);
async function loadModels() { try { modelsInfo = await api("/api/models"); } catch (e) { modelsInfo = null; } renderSettings(); renderModelRow(); }
async function putSettings(patch) { info.settings = await api("/api/settings", { method: "PUT", body: JSON.stringify(patch) }); return info.settings; }
function licBadge(m) {
  if (!m) return el("span");
  const st = m.licence.state; const tip = [m.licence.spdx, m.licence.note].filter(Boolean).join(" · ");
  return el("span", { class: "pill " + (LIC_CLASS[st] || "warn"), title: tip }, tr("lic_" + st));
}
// A dropdown for one role (speech, vad, llm). Unverified models need one confirmation click.
function modelSelect(role, settingKey) {
  const list = (modelsInfo ? modelsInfo.models : []).filter((m) => m.role === role);
  const chosen = (info.settings && info.settings[settingKey]) || "";
  const auto = modelsInfo && modelByPath(modelsInfo.auto[role]);
  const sel = el("select", { onchange: async (e) => {
    const path = e.target.value, m = modelByPath(path);
    if (m && ["unverified", "custom"].includes(m.licence.state) && !modelsInfo.confirmed.includes(path)) {
      if (!confirm(tr("confirm_" + m.licence.state) + "\n\n" + m.name)) { e.target.value = chosen; return; }
      modelsInfo.confirmed.push(path); await putSettings({ confirmed_models: modelsInfo.confirmed });
    }
    try { await putSettings({ [settingKey]: path }); toast(tr("saved")); } catch (err) { toast(tr("failed")); }
    renderSettings(); renderModelRow();
  } },
    el("option", { value: "" }, `${tr("m_auto")}${auto ? " · " + auto.name : ""}`),
    list.map((m) => el("option", { value: m.path, selected: m.path === chosen }, `${m.name} · ${sizeGiB(m.size)}`)));
  const shown = modelByPath(chosen) || auto;
  return { sel, badge: licBadge(shown), count: list.length };
}
function renderModelRow() {
  const root = $("#model-row"); if (!root) return; root.replaceChildren();
  if (!info || !modelsInfo) return;
  if (view === "3") return;
  const two = view === "2";
  const { sel, badge, count } = two ? modelSelect("llm", "llm_model") : modelSelect("speech", "whisper_model");
  root.append(el("span", {}, tr(two ? "m_llm" : "m_speech") + ":"), count ? sel : el("span", { class: "hint" }, tr("m_none")), count ? badge : "");
}
function renderModelSettings(body) {
  if (!info || !info.settings) return;
  const dirs = el("textarea", { class: "dirs", spellcheck: "false", rows: "3" }); dirs.value = (info.settings.model_dirs || []).join("\n");
  const scanBtn = el("button", { class: "btn", onclick: async () => {
    try { await putSettings({ model_dirs: dirs.value.split("\n").map((x) => x.trim()).filter(Boolean) }); await loadModels(); toast(tr("saved")); } catch (e) { toast(tr("failed")); } } }, tr("scan"));
  const box = el("div", { class: "field" }, el("label", {}, tr("model_dirs")), dirs, el("div", { class: "row" }, scanBtn), el("div", { class: "hint" }, tr("scan_hint")));
  body.append(el("h4", { style: "margin:.6rem 0 0" }, tr("models")), box);
  for (const [role, key, label] of [["speech", "whisper_model", "m_speech"], ["vad", "vad_model", "m_vad"], ["llm", "llm_model", "m_llm"]]) {
    const { sel, badge, count } = modelSelect(role, key);
    body.append(el("div", { class: "field" }, el("label", {}, tr(label)), count ? el("div", { class: "row" }, sel, badge) : el("div", { class: "hint" }, tr("m_none"))));
  }
  const inner = body.querySelectorAll(".field select"); inner.forEach((x) => (x.style.width = "100%"));
}

// ---------------------------------------------------------------- stages row
let view = store.get("view", "1");
function setView(v) {
  view = v; store.set("view", v);
  renderStages(); renderStagePanel();
  const sec = $("#stage1"); sec.classList.remove("enter"); void sec.offsetWidth; sec.classList.add("enter"); // replay the slide-in
}
function renderStagePanel() {
  $("#stage-title").textContent = tr("s" + view + "_title");
  $("#drop-title").textContent = tr(view === "2" ? "drop2_title" : view === "3" ? "drop3_title" : "drop_title");
  if (view === "3") $("#stage-title").textContent = tr("dub_title");
  $("#drop-sub").textContent = tr(view === "2" ? "drop2_sub" : view === "3" ? "drop3_sub" : "drop_sub");
  $("#file").accept = view === "2" || view === "3" ? ".srt" : "audio/*,video/*,.mkv,.m4a,.wav,.mp3,.mp4,.webm,.ogg,.flac,.srt";
  const three = view === "3";
  $("#drop").hidden = false; $("#jobs").hidden = false; $("#stage3-note").hidden = true;
  if (three) { loadVoice(); Object.keys(plans).forEach((k) => delete plans[k]); }
  renderModelRow(); renderJobs();
}
function renderStages() {
  const root = $("#stages"); root.replaceChildren();
  const card = (n, ready) => el("button", { class: "stage " + (view === String(n) ? "active" : ready ? "" : "soon"), onclick: () => setView(String(n)),
    "aria-pressed": String(view === String(n)) },
    el("span", { class: "pill tag" + (ready ? " ok" : "") }, tr(ready ? "ready" : "soon")),
    el("h4", {}, el("span", { class: "num" }, String(n)), tr("stage" + n)),
    el("p", {}, tr("p" + n)), el("p", { class: "io" }, tr("in" + n)), el("p", { class: "io" }, tr("out" + n)));
  root.append(card(1, true), card(2, true), card(3, true));
}
function renderEngine() {
  const e = $("#engine"); const ok = info && info.engines && info.engines.ok;
  e.className = "pill " + (ok ? "ok" : "bad"); e.textContent = ok ? tr("engine_ok") : tr("engine_bad");
  e.title = ok ? "" : (info && info.engines && info.engines.error) || "";
}

// ---------------------------------------------------------------- jobs
let info = null, jobs = [];
const sources = {}; // EventSource per running job

function stepPill(s) {
  const label = tr("st_" + s.key);
  const extra = s.key === "transcribe" && s.status === "running" ? ` ${s.estimated ? "~" : ""}${s.pct ?? 0}%` : "";
  return el("span", { class: "step " + s.status }, el("i", { class: "dot" }), label + extra);
}
function cancelBtn(j) {
  return el("button", { class: "btn danger", onclick: async () => {
    if (!confirm(tr("cancel_confirm"))) return;
    try { const upd = await api(`/api/jobs/${j.id}/cancel`, { method: "POST" }); const i = jobs.findIndex((x) => x.id === upd.id); if (i >= 0) jobs[i] = upd; renderJobs(); follow(upd); toast(tr("cancelled")); }
    catch (e) { toast(e.message); }
  } }, tr("cancel_run"));
}
function jobCard(j) {
  const run = j.status === "running" || j.status === "queued";
  const tstep = j.steps.find((s) => s.key === "transcribe");
  const head = el("div", { class: "job-head" },
    el("div", { class: "job-name ar", dir: "auto" }, j.name),
    el("span", { class: "pill " + (j.status === "done" ? "ok" : j.status === "error" ? "bad" : "") }, tr(j.status)));
  const card = el("div", { class: "job", "data-id": j.id }, head, el("div", { class: "steps" }, j.steps.map(stepPill)));
  if (run) {
    const loading = tstep.status === "running" && (tstep.pct ?? 0) === 0;
    const bar = el("div", { class: "bar" + (loading || j.status === "queued" ? " busy" : "") }, el("i", { style: `width:${tstep.pct ?? 0}%` }));
    card.append(bar);
    const note = loading ? tr("loading_model") + "…" : j.eta_seconds ? `${tr("eta")}: ${fmtEta(j.eta_seconds)}` : "";
    const timer = clock(j.started_at, j.now);
    card.append(el("div", { class: "eta" }, timer ? ["⏱ ", timer] : null, note ? (timer ? "  ·  " : "") + note : null));
  }
  if (j.models && j.models.whisper) card.append(el("div", { class: "models" }, `${tr("model_label")}: ${j.models.whisper}`));
  if (j.error) card.append(el("div", { class: "err", dir: "ltr" }, j.error));
  const btns = el("div", { class: "row", style: "margin-top:.8rem" });
  if (run) btns.append(cancelBtn(j));
  if (j.status === "done") {
    btns.append(el("button", { class: "btn primary", onclick: () => openAudit(j.id) }, tr("open_audit")));
    btns.append(el("a", { class: "btn", href: `/api/jobs/${j.id}/srt` }, tr("download")));
    if (j.took) btns.append(el("span", { class: "hint" }, `${tr("took")} ${fmtEta(j.took)}`));
  }
  if ((j.status === "done" || j.status === "error") && !String(j.source || "").startsWith("srt")) {
    btns.append(el("button", { class: "btn", onclick: async () => {
      if (!confirm(tr("retrans_confirm"))) return;
      try { const upd = await api(`/api/jobs/${j.id}/retranscribe`, { method: "POST" }); const i = jobs.findIndex((x) => x.id === upd.id); if (i >= 0) jobs[i] = upd; renderJobs(); follow(upd); }
      catch (e) { toast(e.message); }
    } }, tr("retrans")));
  }
  btns.append(el("div", { class: "spacer" }), el("button", { class: "btn ghost", onclick: () => openLog(j) }, tr("log")),
    el("button", { class: "btn ghost", onclick: () => removeJob(j.id) }, tr("del")));
  card.append(btns);
  return card;
}
let jobsSig = "", voiceEl = null, voiceSig = "", voiceOpen = null;
function renderJobs() {
  const root = $("#jobs"); if (!root) return;
  const shown = jobs.filter((j) => (view === "3" ? j.en && j.en.status === "done" : view === "2" ? j.status === "done" && j.source !== "srt-en" : !String(j.source || "").startsWith("srt")));
  // Nothing visible changed (the 8-second safety refresh, a progress event with the same numbers): leave the page alone.
  const sig = JSON.stringify([view, prefs.lang, shown.map((j) => ({ ...j, now: 0 })), view === "3" ? [plans, voice] : 0]);
  if (sig === jobsSig && root.children.length) return;
  jobsSig = sig;
  const y = window.scrollY, h = root.offsetHeight;
  root.style.minHeight = h + "px"; // the page keeps its height while the cards are rebuilt, so it cannot jump
  const old = new Set([...root.children].map((c) => c.dataset.id).filter(Boolean));
  const cards = shown.map((j) => {
    const card = view === "3" ? jobCard3(j) : view === "2" ? jobCard2(j) : jobCard(j);
    if (old.has(j.id)) card.style.animation = "none"; // do not replay the entrance on every progress update
    return card;
  });
  [...root.children].forEach((c) => { if (c !== voiceEl) c.remove(); });
  if (view === "3") {
    const vs = JSON.stringify([voice, info && info.settings, prefs.lang]);
    if (!voiceEl || vs !== voiceSig) { const fresh = voiceBox(); if (voiceEl && voiceEl.parentNode) voiceEl.replaceWith(fresh); voiceEl = fresh; voiceSig = vs; }
    if (!voiceEl.parentNode) root.prepend(voiceEl);
  } else if (voiceEl) voiceEl.remove();
  root.append(...cards);
  if (!shown.length) root.append(el("p", { class: "hint" }, tr(view === "3" ? "dub_none" : view === "2" ? "no_ar" : "none")));
  root.style.minHeight = "";
  if (window.scrollY !== y) window.scrollTo(0, y);
}
const descDraft = {};
const plans = {}; // per job: which spoken pieces are remembered (null while loading)
async function refreshPlan(id) {
  plans[id] = null;
  try { plans[id] = await api(`/api/jobs/${id}/dubplan`); } catch (e) { plans[id] = false; }
  renderJobs();
}
const syncs = {}, syncOpen = new Set(); // per job: the timing report of the last dub
async function refreshSync(id) {
  syncs[id] = null;
  try { syncs[id] = await api(`/api/jobs/${id}/dubsync`); } catch (e) { syncs[id] = false; }
  renderJobs();
}
function syncBox(id) {
  const r = syncs[id];
  if (!r || !r.lines) return null;
  const p = r.problems || [], gap = Math.round((r.dub_end - r.media_end) * 10) / 10;
  const why = (x) => x.why.map((w) => tr("sync_" + w)).join(", ");
  const det = el("details", { class: "settings-fold", open: syncOpen.has(id), ontoggle: (e) => { e.target.open ? syncOpen.add(id) : syncOpen.delete(id); } },
    el("summary", {}, p.length ? `${tr("sync_title")}: ${p.length} / ${r.lines} ${tr("sync_pieces")}` : `${tr("sync_title")}: ${tr("sync_ok")}`),
    el("div", { class: "hint" }, `${tr("sync_end")}: ${r.dub_end}s · ${tr("sync_video")}: ${r.media_end}s (${gap > 0 ? "+" : ""}${gap}s)`),
    ...p.map((x) => el("div", { class: "field", style: "margin:.5rem 0" },
      el("div", { class: "hint" }, `#${x.n} · ${x.start.toFixed(1)}s · ${x.off > 0 ? "+" : ""}${x.off}s · ${why(x)}` + (x.fit_words ? ` · ${tr("sync_fit")} ≈${x.fit_words}, ${tr("sync_has")} ${x.words}` : "") + (x.gap > 0.5 ? ` · ${tr("sync_gap")} ${x.gap}s` : "")),
      el("div", { dir: "ltr" }, x.text))),
    p.length ? el("div", { class: "hint" }, tr("sync_hint")) : null);
  return det;
}
async function startDub(id, body) {
  const upd = await api(`/api/jobs/${id}/dub`, { method: "POST", body: JSON.stringify(body) });
  const i = jobs.findIndex((x) => x.id === upd.id); if (i >= 0) jobs[i] = upd;
  delete plans[id]; renderJobs(); follow(upd);
}
function jobCard2(j) {
  const en = j.en || {}, busy = en.status === "queued" || en.status === "running";
  const card = el("div", { class: "job", "data-id": j.id },
    el("div", { class: "job-head" }, el("div", { class: "job-name ar", dir: "auto" }, j.name),
      el("span", { class: "pill" }, tr(String(j.source || "").startsWith("srt") ? "src_srt" : "src_asr")),
      el("span", { class: "pill " + (en.status === "done" ? "ok" : en.status === "error" ? "bad" : "") }, en.status ? tr(en.status) : "—")));
  const desc = el("textarea", { class: "desc", rows: "2", dir: "auto", placeholder: tr("desc_ph"), disabled: busy,
    oninput: (e) => (descDraft[j.id] = e.target.value) }, descDraft[j.id] ?? j.description ?? "");
  card.append(el("label", { class: "hint" }, tr("desc_label")), desc);
  if (busy) {
    const loading = en.note === "loading", first = !loading && !en.pct;
    card.append(el("div", { class: "models" }, "EN · " + (en.model || "")),
      el("div", { class: "bar" + (loading || first ? " busy" : "") }, el("i", { style: `width:${en.pct || 0}%` })),
      el("div", { class: "eta" }, clock(en.started_at, j.now) ? ["⏱ ", clock(en.started_at, j.now), "  ·  "] : null, loading ? tr("en_loading") + "…" : first ? tr("en_working") + "…" : `${en.note}${en.eta ? " · " + tr("eta") + ": " + fmtEta(en.eta) : ""}`));
  }
  if (en.status === "error") card.append(el("div", { class: "err", dir: "ltr" }, en.error));
  if (en.status === "done" && en.flagged) card.append(el("button", { class: "err linklike", onclick: () => openAudit(j.id, "en", true) }, `${en.flagged} ${tr("en_flag")}`));
  if (en.model && en.status === "done") card.append(el("div", { class: "models" }, `${tr("model_label")}: ${en.model}`));
  const btns = el("div", { class: "row", style: "margin-top:.8rem" },
    el("button", { class: "btn" + (en.status === "done" ? "" : " primary"), disabled: busy, onclick: async () => {
      try {
        const upd = await api(`/api/jobs/${j.id}/translate`, { method: "POST", body: JSON.stringify({ description: desc.value }) });
        delete descDraft[j.id]; const i = jobs.findIndex((x) => x.id === upd.id); if (i >= 0) jobs[i] = upd; renderJobs(); follow(upd);
      } catch (e) { toast(e.message); }
    } }, tr(en.status === "done" ? "retranslate" : "translate")));
  if (busy) btns.append(cancelBtn(j));
  if (en.status === "done" && en.seconds) btns.append(el("span", { class: "hint" }, `${tr("took")} ${fmtEta(en.seconds)}`));
  if (en.status === "done") btns.append(el("button", { class: "btn primary", onclick: () => openAudit(j.id, "en") }, tr("review_en")),
    el("a", { class: "btn", href: `/api/jobs/${j.id}/srt?lang=en` }, tr("download_en")),
    el("a", { class: "btn", href: `/api/jobs/${j.id}/bundle`, download: "" }, tr("bundle")));
  btns.append(el("div", { class: "spacer" }), el("button", { class: "btn ghost", onclick: () => openLog(j) }, tr("log")),
    el("a", { class: "btn ghost", href: `/api/jobs/${j.id}/srt` }, tr("download")));
  card.append(btns);
  return card;
}
let voice = null;
async function loadVoice() { try { voice = await api("/api/voice"); } catch (e) { voice = null; } if (view === "3") renderJobs(); }
function voiceBox() {
  const v = voice || {}, s = (info && info.settings) || {};
  const save = async (k, val) => { try { await putSettings({ [k]: val }); await loadVoice(); toast(tr("saved")); } catch { toast(tr("failed")); } };
  const text = (label, key, ph, mono) => el("div", { class: "field" }, el("label", {}, label),
    el("input", { type: "text", class: "num" + (mono ? " mono" : ""), dir: "auto", placeholder: ph || "", value: s[key] || "", onchange: (e) => save(key, e.target.value.trim()) }));
  const file = el("input", { type: "file", accept: "audio/*,video/*", hidden: true, onchange: async (e) => {
    const f = e.target.files[0]; if (!f) return;
    try { toast(tr("voice_reading")); await api("/api/voice", { method: "POST", body: f }); info = await api("/api/info"); await loadVoice(); toast(tr("saved")); } catch (err) { toast(err.message); }
  } });
  const miss = [];
  if (!v.reference) miss.push(tr("voice_upload")); if (!v.python) miss.push(tr("voice_py")); if (!v.model) miss.push(tr("voice_model")); if (v.ffmpeg === false) miss.push("ffmpeg");
  const box = el("div", { class: "job" },
    el("div", { class: "job-head" }, el("div", { class: "job-name" }, tr("voice_box")),
      el("span", { class: "pill " + (v.ready ? "ok" : "bad") }, v.ready ? tr("ready") : tr("voice_missing"))),
    el("p", { class: "hint" }, v.reference ? tr("voice_ok") : tr("voice_none")),
    el("div", { class: "row" }, file, el("button", { class: "btn", onclick: () => file.click() }, tr("voice_upload")),
      v.reference ? el("audio", { controls: true, src: "/api/voice/sample?" + Date.now(), style: "height:2.2rem" }) : null),
    el("details", { class: "settings-fold", open: voiceOpen ?? !v.ready, ontoggle: (e) => { voiceOpen = e.target.open; } },
    el("summary", {}, tr("voice_settings")),
    text(tr("voice_text"), "voice_text", "Hello, this is my voice...", false),
    ...(v.python ? [] : [text(tr("voice_py"), "tts_python", "/path/to/venv/bin/python", true)]),
    ...((v.models && v.models.length) ? [el("div", { class: "field" }, el("label", {}, tr("voice_model")),
      el("select", { onchange: (e) => save("tts_model", e.target.value) },
        [el("option", { value: "", selected: !s.tts_model }, tr("voice_model_auto") + (v.model ? " — " + v.model.split("/").pop() : "")),
          ...v.models.map((m) => el("option", { value: m.path, selected: s.tts_model === m.path }, m.name + (m.gb ? " · " + m.gb + " GB" : "")))]),
      el("div", { class: "hint" }, tr("voice_model_hint")))]
      : [text(tr("voice_model"), "tts_model", v.model || "", true)]),
    el("div", { class: "field" }, el("label", {}, tr("voice_join")),
      el("select", { onchange: (e) => save("dub_join", e.target.value === "1") }, [["1", tr("join_sent")], ["0", tr("join_line")]].map(([v, t]) => el("option", { value: v, selected: (s.dub_join !== false ? "1" : "0") === v }, t)))),
    el("div", { class: "field" }, el("label", {}, tr("voice_temp")),
      el("input", { type: "number", class: "num", min: "0.1", max: "1", step: "0.05", value: String(s.tts_temperature ?? 0.7), onchange: (e) => save("tts_temperature", Number(e.target.value)) })),
    el("div", { class: "field" }, el("label", {}, tr("voice_dtype")),
      el("select", { onchange: (e) => save("tts_dtype", e.target.value) }, ["float32", "bfloat16"].map((d) => el("option", { value: d, selected: (s.tts_dtype || "float32") === d }, d)))),
    el("div", { class: "field" }, el("label", {}, tr("voice_batch")),
      el("input", { type: "number", class: "num", min: "1", max: "16", value: String(s.tts_batch ?? 4), onchange: (e) => save("tts_batch", Number(e.target.value)) })),
    el("div", { class: "field" }, el("label", {}, tr("voice_bg")),
      el("input", { type: "number", class: "num", min: "0", max: "100", value: String(s.dub_background ?? 0), onchange: (e) => save("dub_background", Number(e.target.value)) })),
    el("div", { class: "field" }, el("label", {}, tr("voice_min")),
      el("input", { type: "number", class: "num", min: "0.6", max: "1", step: "0.01", value: String(s.dub_min_speed ?? 0.92), onchange: (e) => save("dub_min_speed", Number(e.target.value)) })),
    el("div", { class: "field" }, el("label", {}, tr("voice_early")),
      el("input", { type: "number", class: "num", min: "0", max: "6", step: "0.5", value: String(s.dub_max_early ?? 0.5), onchange: (e) => save("dub_max_early", Number(e.target.value)) })),
    el("div", { class: "field" }, el("label", {}, tr("voice_keep")),
      el("input", { type: "number", class: "num", min: "0.5", max: "30", step: "0.5", value: String(s.dub_keep_pause ?? 1.5), onchange: (e) => save("dub_keep_pause", Number(e.target.value)) })),
    el("div", { class: "field" }, el("label", {}, tr("voice_speed")),
      el("input", { type: "number", class: "num", min: "1", max: "1.6", step: "0.05", value: String(s.dub_max_speed ?? 1.3), onchange: (e) => save("dub_max_speed", Number(e.target.value)) }))));
  if (miss.length && voice) box.append(el("div", { class: "err" }, tr("voice_missing") + ": " + miss.join(" · ")));
  box.append(el("p", { class: "hint" }, tr("dub_slow")));
  return box;
}
function jobCard3(j) {
  const d = j.dub || {}, busy = d.status === "queued" || d.status === "running";
  const card = el("div", { class: "job", "data-id": j.id },
    el("div", { class: "job-head" }, el("div", { class: "job-name ar", dir: "auto" }, j.name),
      el("span", { class: "pill " + (d.status === "done" ? "ok" : d.status === "error" ? "bad" : "") }, d.status ? tr(d.status) : "—")));
  if (busy) {
    const loading = d.note === "loading", first = !loading && !d.pct;
    card.append(el("div", { class: "bar" + (loading || first ? " busy" : "") }, el("i", { style: `width:${d.pct || 0}%` })),
      el("div", { class: "eta" }, clock(d.started_at, j.now) ? ["⏱ ", clock(d.started_at, j.now), "  ·  "] : null, loading ? tr("dub_loading") + "…" : d.note === "assembling" ? tr("dub_assembling") + "…" : `${d.note || ""}${d.eta ? " · " + tr("eta") + ": " + fmtEta(d.eta) : ""}`));
  }
  if (d.status === "error") card.append(el("div", { class: "err", dir: "ltr" }, d.error));
  if (d.status === "done") {
    card.append(d.video ? el("video", { controls: true, playsinline: true, src: `/api/jobs/${j.id}/dub?kind=mp4`, style: "width:100%;max-height:50vh;border-radius:10px;margin-top:.6rem" })
      : el("audio", { controls: true, src: `/api/jobs/${j.id}/dub?kind=wav`, style: "width:100%;margin-top:.6rem" }));
  }
  const pl = plans[j.id], done = d.status === "done";
  if (done && pl === undefined) refreshPlan(j.id);
  if (done && syncs[j.id] === undefined) refreshSync(j.id);
  const box = done ? syncBox(j.id) : null;
  if (box) card.append(box);
  const todo = pl ? pl.todo : 0, ready = voice && voice.ready;
  const go = (body) => async () => { try { await startDub(j.id, body); } catch (e) { toast(e.message); } };
  const btns = el("div", { class: "row", style: "margin-top:.8rem" },
    el("button", { class: "btn" + (done ? "" : " primary"), disabled: busy || !ready, onclick: go({ mode: "changed" }) },
      !done ? tr("dub") : todo ? `${tr("dub_changed")} (${todo})` : tr("dub_rebuild")),
    done ? el("button", { class: "btn", disabled: busy || !ready, onclick: () => { if (confirm(tr("dub_all_confirm"))) go({ mode: "all" })(); } }, tr("dub_all")) : null,
    el("button", { class: "btn", onclick: () => openAudit(j.id, "en") }, tr("review_en")));
  if (busy) btns.append(cancelBtn(j));
  if (done && d.seconds) btns.append(el("span", { class: "hint" }, `${tr("took")} ${fmtEta(d.seconds)}`));
  if (done && todo) card.append(el("div", { class: "hint" }, `${todo} ${tr("lines_changed")}`));
  if (d.status === "done") {
    btns.append(el("a", { class: "btn", href: `/api/jobs/${j.id}/dub?kind=wav`, download: "" }, tr("dub_wav")));
    if (d.video) btns.append(el("a", { class: "btn", href: `/api/jobs/${j.id}/dub?kind=mp4`, download: "" }, tr("dub_mp4")));
  }
  if (d.status === "done") btns.append(el("a", { class: "btn primary", href: `/api/jobs/${j.id}/bundle`, download: "" }, tr("bundle")));
  btns.append(el("div", { class: "spacer" }), el("button", { class: "btn ghost", onclick: () => openLog(j) }, tr("log")));
  card.append(btns);
  return card;
}
function follow(job) {
  const enBusy = ["en", "dub"].some((k) => job[k] && ["queued", "running"].includes(job[k].status));
  if (sources[job.id] || !(["queued", "running"].includes(job.status) || enBusy)) return;
  const es = new EventSource(`/api/jobs/${job.id}/events`); sources[job.id] = es;
  es.onmessage = (m) => {
    const j = JSON.parse(m.data); const i = jobs.findIndex((x) => x.id === j.id);
    if (i >= 0 && (jobs[i].dub || {}).status !== (j.dub || {}).status) { delete plans[j.id]; delete syncs[j.id]; }
    if (i >= 0) jobs[i] = j; else jobs.unshift(j);
    renderJobs();
    const busy = ["queued", "running"].includes(j.status) || ["en", "dub"].some((k) => j[k] && ["queued", "running"].includes(j[k].status));
    if (!busy) { es.close(); delete sources[j.id]; }
  };
  es.onerror = () => { es.close(); delete sources[job.id]; };
}
async function loadJobs() { try { jobs = await api("/api/jobs"); renderJobs(); jobs.forEach(follow); } catch (e) { /* server restarting */ } }
async function removeJob(id, confirmed) {
  if (!confirmed && !confirm(tr("confirm_del"))) return;
  try { await api(`/api/jobs/${id}`, { method: "DELETE" }); jobs = jobs.filter((j) => j.id !== id); renderJobs(); } catch (e) { toast(e.message); }
}

// ---------------------------------------------------------------- upload with a progress bar
function upload(file) {
  const bar = $("#upbar"), fill = bar.firstElementChild; bar.hidden = false; fill.style.width = "0";
  const x = new XMLHttpRequest();
  x.open("POST", "/api/jobs?name=" + encodeURIComponent(file.name));
  x.upload.onprogress = (e) => { if (e.lengthComputable) fill.style.width = (100 * e.loaded / e.total) + "%"; };
  x.onload = () => {
    bar.hidden = true;
    if (x.status === 201) {
      const j = JSON.parse(x.responseText); jobs.unshift(j); renderJobs(); follow(j);
      const home = j.source === "srt" ? "2" : j.source === "srt-en" ? "3" : null; // a subtitle file goes to the stage it belongs to
      if (home && view !== home) { toast(tr(home === "2" ? "srt_to2" : "srt_to3")); setView(home); }
    }
    else { try { toast(JSON.parse(x.responseText).error); } catch { toast(tr("failed")); } }
  };
  x.onerror = () => { bar.hidden = true; toast(tr("failed")); };
  x.send(file);
}
const drop = $("#drop");
$("#file").onchange = (e) => { if (e.target.files[0]) upload(e.target.files[0]); e.target.value = ""; };
["dragenter", "dragover"].forEach((n) => drop.addEventListener(n, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((n) => drop.addEventListener(n, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f) upload(f); });

// ---------------------------------------------------------------- the audit editor
let cur = null, cues = [], dirty = false, activeIdx = -1, cueLang = "ar";
let dubPlan = null; const redoMarks = new Set(); // English editor: what a dub would speak now
const pieceOf = (n) => (dubPlan ? dubPlan.lines.find((p) => n >= p.n && n <= p.last) : null);
function markCues() {
  const rows = $("#cues").children, on = cueLang === "en" && dubPlan && dubPlan.dubbed;
  [...rows].forEach((row, i) => {
    const p = on ? pieceOf(i + 1) : null, b = row.querySelector(".speak");
    row.classList.toggle("stale", !!p && !p.cached);
    if (b) { b.hidden = !(p && p.n === i + 1); b.classList.toggle("on", !!p && redoMarks.has(p.n)); }
  });
  const btn = $("#audit-dub");
  btn.hidden = !(cueLang === "en" && voice && voice.ready && dubPlan);
  if (!btn.hidden) {
    const extra = [...redoMarks].filter((n) => dubPlan.lines.some((p) => p.n === n && p.cached)).length;
    btn.textContent = `${tr("dub_now")} (${dubPlan.todo + extra})`;
  }
}
async function loadDubPlan() {
  dubPlan = null; redoMarks.clear();
  if (cueLang === "en" && cur) { try { dubPlan = await api(`/api/jobs/${cur.id}/dubplan`); } catch (e) { dubPlan = null; } }
  markCues();
}
$("#audit-dub").onclick = async () => {
  try {
    if (dirty) await saveCues(true);
    await startDub(cur.id, { mode: "changed", lines: [...redoMarks] });
    toast(tr("dub_started")); await closeAudit(); setView("3");
  } catch (e) { toast(e.message); }
};
const video = $("#video");

async function openAudit(id, lang = "ar", jump = false) {
  try {
    cueLang = lang;
    const [job, data] = await Promise.all([api(`/api/jobs/${id}`), api(`/api/jobs/${id}/cues?lang=${lang}`)]);
    cur = job; cues = data.cues; dirty = false; activeIdx = -1; again.clear(); updateAgain();
    undoStack.length = 0; $("#t-undo").disabled = true; fillShiftScope(); levels = null;
    $("#audit-title").textContent = job.name; $("#audit-dl").href = `/api/jobs/${id}/srt?lang=${lang}`;
    $("#overlay").dir = lang === "en" ? "ltr" : "rtl"; $("#overlay").classList.toggle("ar", lang !== "en");
    if (job.media) video.src = `/api/jobs/${id}/media`; else { video.removeAttribute("src"); video.load(); toast(tr("no_media")); }
    $("#suggest").hidden = true; $("#saved").hidden = true;
    watchPreview(job);
    renderCues();
    if (voice === null) { try { voice = await api("/api/voice"); } catch (e) { /* no voice info */ } }
    loadDubPlan();
    updateNext();
    if (lang === "ar") loadLevels();
    if (jump) setTimeout(() => nextBad(true), 350);
    const a = $("#audit"); a.classList.add("open"); a.setAttribute("aria-hidden", "false");
  } catch (e) { toast(e.message); }
}
// ---------------------------------------------------------------- subtitle look (saved on the server, so every browser agrees)
const STYLE_DEFAULT = { size: 2.4, bottom: 10, color: "#ffffff", weight: 700, shadow: "outline", bg: "none", bg_opacity: 55 };
const SHADOWS = {
  none: "none", soft: "0 .04em .12em rgba(0,0,0,.85)",
  strong: "0 0 .1em #000, 0 .04em .2em #000, 0 .08em .35em #000",
  outline: "-.06em 0 #000, .06em 0 #000, 0 -.06em #000, 0 .06em #000, -.05em -.05em #000, .05em -.05em #000, -.05em .05em #000, .05em .05em #000",
};
let subStyle = { ...STYLE_DEFAULT }, styleTimer;
function applyStyle() {
  const p = $("#player"), o = $("#overlay"), st = subStyle;
  p.style.setProperty("--sub-size", st.size); p.style.setProperty("--sub-bottom", st.bottom + "%");
  p.style.setProperty("--sub-color", st.color); p.style.setProperty("--sub-weight", st.weight);
  p.style.setProperty("--sub-shadow", SHADOWS[st.shadow] || "none");
  p.style.setProperty("--sub-bg", st.bg === "none" ? "transparent" : `rgba(0,0,0,${st.bg_opacity / 100})`);
  o.classList.toggle("bar", st.bg === "bar");
}
function saveStyleSoon() { clearTimeout(styleTimer); styleTimer = setTimeout(() => { putSettings({ sub_style: subStyle }).catch(() => toast(tr("failed"))); }, 500); }
function renderStyleBox() {
  const box = $("#stylebox"); box.replaceChildren();
  const set = (k, v) => { subStyle[k] = v; applyStyle(); updateOverlay(); saveStyleSoon(); };
  const range = (key, label, min, max, step) => el("label", {}, el("div", { class: "line" }, label, el("span", {}, String(subStyle[key]))),
    el("input", { type: "range", min, max, step, value: String(subStyle[key]), oninput: (e) => { e.target.previousSibling.lastChild.textContent = e.target.value; set(key, Number(e.target.value)); } }));
  const pick = (key, label, opts) => el("label", {}, label, el("select", { onchange: (e) => set(key, key === "weight" ? Number(e.target.value) : e.target.value) },
    opts.map(([v, t]) => el("option", { value: String(v), selected: String(v) === String(subStyle[key]) }, tr(t)))));
  box.append(
    range("size", tr("st_size"), 1, 6, 0.1), range("bottom", tr("st_bottom"), 2, 40, 1),
    el("div", { class: "line" }, tr("st_color"), el("input", { type: "color", value: subStyle.color, oninput: (e) => set("color", e.target.value) })),
    pick("weight", tr("st_weight"), [[400, "w_normal"], [600, "w_semi"], [700, "w_bold"], [800, "w_black"]]),
    pick("shadow", tr("st_shadow"), [["none", "sh_none"], ["soft", "sh_soft"], ["strong", "sh_strong"], ["outline", "sh_outline"]]),
    pick("bg", tr("st_bg"), [["none", "bg_none"], ["box", "bg_box"], ["bar", "bg_bar"]]),
    range("bg_opacity", tr("st_opacity"), 0, 100, 5),
    el("button", { class: "btn", onclick: () => { subStyle = { ...STYLE_DEFAULT }; applyStyle(); updateOverlay(); saveStyleSoon(); renderStyleBox(); } }, tr("st_reset")));
}
function toggleStyleBox(force) {
  const box = $("#stylebox"), open = force ?? !box.classList.contains("open");
  box.classList.toggle("open", open); box.setAttribute("aria-hidden", String(!open)); $("#player").classList.toggle("styling", open);
  if (open) renderStyleBox(); updateOverlay();
}
function toggleFullscreen() {
  const p = $("#player");
  if (document.fullscreenElement) document.exitFullscreen(); else if (p.requestFullscreen) p.requestFullscreen(); else if (p.webkitRequestFullscreen) p.webkitRequestFullscreen();
}
$("#btn-style").onclick = () => toggleStyleBox();
$("#btn-full").onclick = toggleFullscreen;
video.addEventListener("dblclick", toggleFullscreen);
// Some browsers (Firefox, Safari, phones) still offer their own fullscreen button, which makes only the
// bare <video> fullscreen and drops our overlay. In that case the browser's own captions take over.
const nativeTrack = video.addTextTrack("subtitles", "Sawtak", "");
function nativeSubs(on) {
  for (const c of [...(nativeTrack.cues || [])]) nativeTrack.removeCue(c);
  if (on) for (const c of cues) if (c.text) nativeTrack.addCue(new VTTCue(c.start, c.end, c.text.replace(/&/g, "&amp;").replace(/</g, "&lt;")));
  nativeTrack.mode = on ? "showing" : "disabled";
}
const videoOnlyFull = () => document.fullscreenElement === video || document.webkitFullscreenElement === video || !!video.webkitDisplayingFullscreen;
["fullscreenchange", "webkitfullscreenchange"].forEach((n) => document.addEventListener(n, () => nativeSubs(videoOnlyFull())));
video.addEventListener("webkitbeginfullscreen", () => nativeSubs(true));
video.addEventListener("webkitendfullscreen", () => nativeSubs(false));
document.addEventListener("keydown", (e) => {
  if (e.key.toLowerCase() === "f" && $("#audit").classList.contains("open") && !/TEXTAREA|INPUT|SELECT/.test(document.activeElement.tagName)) toggleFullscreen();
});

// The picture may need a converted copy (e.g. old MPEG-4 video in a .mov). Wait for it, then swap.
let previewTimer;
function watchPreview(job) {
  clearTimeout(previewTimer);
  const note = $("#preview-note");
  note.hidden = !["building", "failed"].includes(job.preview);
  note.textContent = job.preview === "building" ? tr("preview_wait") : job.preview === "failed" ? tr("preview_failed") : "";
  if (job.preview !== "building") return;
  previewTimer = setTimeout(async () => {
    try {
      const j = await api(`/api/jobs/${job.id}`);
      if (j.preview === "ready" && cur && cur.id === j.id) {
        const t = video.currentTime, playing = !video.paused;
        video.src = `/api/jobs/${j.id}/media?v=ready`; video.currentTime = t; if (playing) video.play();
      }
      if (cur && cur.id === j.id) watchPreview(j);
    } catch (e) { /* try again on the next open */ }
  }, 3000);
}
async function closeAudit() {
  const a = $("#audit"); if (!a.classList.contains("open")) return;
  if (dirty) await saveCues(true);
  a.classList.remove("open"); a.setAttribute("aria-hidden", "true"); video.pause(); clearTimeout(previewTimer);
}
$("#audit-back").onclick = closeAudit;
$("#audit-save").onclick = () => saveCues(false);

function fit(t) { t.style.height = "auto"; t.style.height = t.scrollHeight + 2 + "px"; }
function renderCues() {
  const root = $("#cues"); root.replaceChildren();
  cues.forEach((c, i) => {
    const en = cueLang === "en";
    const ta = el("textarea", { class: en ? "" : "ar", dir: en ? "ltr" : "rtl", rows: "1", spellcheck: en ? "true" : "false" }); ta.value = c.text;
    ta.addEventListener("input", () => { c.text = ta.value; dirty = true; fit(ta); if (i === activeIdx) updateOverlay(); });
    ta.addEventListener("focus", () => { video.currentTime = c.start + 0.01; });
    const chips = el("div", { class: "chips" }, (c.changes || []).map((ch) => el("button", { class: "chip ar", title: tr("revert"),
      onclick: (e) => { if (ta.value.includes(ch.after)) { ta.value = ta.value.replace(ch.after, ch.before); c.text = ta.value; dirty = true; fit(ta); e.target.remove(); } } },
      `${ch.before} ← ${ch.after}`)));
    const row = el("div", { class: "cue" + (c.bad ? " flag" : ""), "data-i": i },
      el("div", { class: "side" }, el("button", { class: "time", onclick: () => { video.currentTime = c.start + 0.01; video.play(); } }, fmtTime(c.start)),
        en ? el("button", { class: "speak", hidden: true, title: tr("speak_again"), onclick: (e) => { const p = pieceOf(i + 1); if (!p) return; if (redoMarks.has(p.n)) redoMarks.delete(p.n); else redoMarks.add(p.n); markCues(); } }, "🔊") : null,
        el("button", { class: "again", title: tr(en ? "translate_again" : "hear_again"), onclick: (e) => { if (again.has(i)) again.delete(i); else again.add(i); e.currentTarget.classList.toggle("on", again.has(i)); updateAgain(); } }, en ? "↻" : "🎧")),
      el("div", {}, ta, chips, el("div", { class: "sugg" }), rowTools(c, i, ta), el("div", { class: "gaps" })));
    root.append(row); requestAnimationFrame(() => fit(ta));
  });
  renderGaps();
  markCues();
}
function updateOverlay() {
  const o = $("#overlay"); o.style.opacity = prefs.overlay ? 1 : 0;
  const sample = $("#stylebox").classList.contains("open") && activeIdx < 0;
  o.firstElementChild.textContent = activeIdx >= 0 ? cues[activeIdx].text : sample ? tr("sample") : "";
}
video.addEventListener("timeupdate", () => {
  const t = video.currentTime; let idx = cues.findIndex((c) => t >= c.start && t < c.end);
  if (idx === activeIdx) return;
  const rows = $("#cues").children;
  if (rows[activeIdx]) rows[activeIdx].classList.remove("now");
  activeIdx = idx; updateOverlay();
  if (idx >= 0 && rows[idx]) { rows[idx].classList.add("now"); if (prefs.follow && !video.paused) rows[idx].scrollIntoView({ block: "center", behavior: "smooth" }); }
});
const again = new Set(); // lines marked to be heard (Arabic) or translated (English) again
function updateAgain() {
  const b = $("#audit-redo"); b.hidden = !again.size; b.disabled = false;
  b.textContent = `${tr(cueLang === "en" ? "redo_translate" : "redo_hear")} (${again.size})`;
}
$("#audit-redo").onclick = async () => {
  const b = $("#audit-redo"), idx = [...again].sort((x, y) => x - y);
  b.disabled = true; b.textContent = tr("working");
  try {
    const { results } = await api(`/api/jobs/${cur.id}/${cueLang === "en" ? "retranslate" : "relisten"}`, { method: "POST", body: JSON.stringify({ spans: idx.map((i) => [cues[i].start, cues[i].end]) }) });
    results.forEach((r, k) => showSuggestions2(idx[k], r.suggestions));
    again.clear(); [...$("#cues").querySelectorAll(".again.on")].forEach((x) => x.classList.remove("on"));
  } catch (e) { toast(e.message); }
  updateAgain();
};
function showSuggestions2(i, list) {
  const row = $("#cues").children[i], box = row && row.querySelector(".sugg"); if (!box) return;
  box.replaceChildren();
  const mine = cues[i].text.trim(), fresh = list.filter((s) => s.text && s.text.trim() !== mine);
  if (!fresh.length) { box.append(el("span", { class: "hint" }, tr("nothing_new"))); return; }
  fresh.forEach((s) => box.append(el("button", { class: "chip " + (cueLang === "en" ? "" : "ar"), dir: cueLang === "en" ? "ltr" : "rtl", onclick: () => {
    const ta = row.querySelector("textarea"); ta.value = s.text; cues[i].text = s.text; dirty = true; fit(ta); box.replaceChildren(); if (i === activeIdx) updateOverlay();
  } }, `${tr("sug_" + s.variant)}: ${s.text}`)));
  box.append(el("button", { class: "chip", onclick: () => box.replaceChildren() }, tr("keep_mine")));
}
function updateNext() {
  const n = cues.filter((c) => c.bad).length, b = $("#audit-next");
  b.hidden = !n; b.textContent = `${tr("next_bad")} (${n})`;
}
function nextBad(fromTop = false) {
  const rows = [...$("#cues").children], flagged = rows.map((r, i) => (r.classList.contains("flag") ? i : -1)).filter((i) => i >= 0);
  if (!flagged.length) { toast(tr("all_good")); return; }
  const at = fromTop ? -1 : activeIdx, i = flagged.find((x) => x > at) ?? flagged[0];
  rows[i].scrollIntoView({ block: "center", behavior: "smooth" });
  const ta = rows[i].querySelector("textarea"); if (ta) ta.focus({ preventScroll: true });
  activeIdx = i;
}
$("#audit-next").onclick = () => nextBad();
async function refreshBad() {
  try {
    const data = await api(`/api/jobs/${cur.id}/cues?lang=${cueLang}`);
    if (data.cues.length !== cues.length) return;
    data.cues.forEach((c, i) => { cues[i].bad = c.bad; });
    [...$("#cues").children].forEach((r, i) => r.classList.toggle("flag", !!cues[i].bad));
    updateNext();
  } catch (e) { /* the list stays as it was */ }
}
// ---------------------------------------------------------------- possible missing speech (Arabic editor)
let levels = null; // {window, db}: how loud the original is, a measure every quarter second
async function loadLevels() {
  levels = null; if (!cur || !cur.media) return;
  const id = cur.id;
  try { const l = await api(`/api/jobs/${id}/levels`); if (cur && cur.id === id) { levels = l; renderGaps(); } } catch (e) { /* no original: no marks */ }
}
// Stretches that are clearly loud (about as loud as the speech that has subtitles) for 1.5 s or more, with no subtitle.
function findGaps() {
  if (cueLang !== "ar" || !levels || !cues.length) return [];
  const w = levels.window, db = levels.db, inside = [];
  cues.forEach((c) => { for (let k = Math.floor(c.start / w); k < Math.ceil(c.end / w) && k < db.length; k++) if (k >= 0) inside.push(db[k]); });
  if (inside.length < 8) return [];
  inside.sort((a, b) => a - b);
  const loud = inside[inside.length >> 1] - 10, covered = new Uint8Array(db.length);
  cues.forEach((c) => { for (let k = Math.floor((c.start - 0.3) / w); k <= Math.ceil((c.end + 0.3) / w); k++) if (k >= 0 && k < db.length) covered[k] = 1; });
  const dismissed = store.get("gap." + cur.id, []), out = [];
  let from = -1, last = -1;
  const close = () => {
    if (from >= 0 && (last + 1 - from) * w >= 1.5) {
      const g = { start: Math.round(from * w * 100) / 100, end: Math.round((last + 1) * w * 100) / 100 };
      if (!dismissed.includes(Math.round(g.start * 2) / 2)) out.push(g);
    }
    from = -1; last = -1;
  };
  for (let k = 0; k < db.length; k++) {
    const isLoud = !covered[k] && db[k] > loud;
    if (isLoud) { if (from < 0) from = k; last = k; } else if (from >= 0 && (covered[k] || k - last > 2)) close();
  }
  close();
  return out;
}
function renderGaps() {
  const rows = [...$("#cues").children]; rows.forEach((r) => { const g = r.querySelector(".gaps"); if (g) g.replaceChildren(); });
  findGaps().forEach((g) => {
    let after = -1; cues.forEach((c, i) => { if (c.start <= g.start) after = i; });
    const host = rows[Math.max(after, 0)] && rows[Math.max(after, 0)].querySelector(".gaps"); if (!host) return;
    const res = el("div", { class: "gapres" });
    const box = el("div", { class: "gapbox" }, el("span", { class: "gaptitle" }, `⚠ ${tr("gap_title")} · ${fmtTime(g.start)}–${fmtTime(g.end)}`),
      el("button", { type: "button", title: tr("gap_play"), onclick: () => { video.currentTime = g.start; video.play(); } }, "▶"),
      el("button", { type: "button", onclick: async (e) => {
        const b = e.currentTarget; b.disabled = true; res.textContent = tr("working");
        try {
          const { results } = await api(`/api/jobs/${cur.id}/relisten`, { method: "POST", body: JSON.stringify({ spans: [[g.start, g.end]] }) });
          const found = results[0].suggestions; res.replaceChildren();
          if (!found.length) res.append(el("span", { class: "hint" }, tr("gap_none")));
          found.forEach((x) => res.append(el("button", { class: "chip ar", type: "button", dir: "rtl", onclick: () => { snapshot(); const fresh = blank(g.start, g.end); fresh.text = x.text; cues.push(fresh); structureChanged(fresh); } }, `${tr("sug_" + x.variant)}: ${x.text}`)));
        } catch (err) { res.replaceChildren(); toast(err.message); }
        b.disabled = false;
      } }, "🎧 " + tr("gap_listen")),
      el("button", { type: "button", onclick: () => { snapshot(); const fresh = blank(g.start, g.end); cues.push(fresh); structureChanged(fresh); } }, "＋ " + tr("gap_add")),
      el("button", { type: "button", title: "✕", onclick: () => { const d = store.get("gap." + cur.id, []); d.push(Math.round(g.start * 2) / 2); store.set("gap." + cur.id, d); renderGaps(); } }, "✕"), res);
    host.append(box);
  });
}
// ---------------------------------------------------------------- subtitle tools (both languages)
const undoStack = [];
const r2 = (x) => Math.round(x * 100) / 100;
function snapshot() { undoStack.push(JSON.stringify(cues)); if (undoStack.length > 40) undoStack.shift(); $("#t-undo").disabled = false; }
// After any change of lines or times: keep time order, forget what is tied to the old line numbers, redraw.
function structureChanged(focus) {
  cues.forEach((c) => { c.changes = []; });
  cues.sort((a, b) => a.start - b.start);
  dirty = true; again.clear(); updateAgain(); dubPlan = null; redoMarks.clear();
  activeIdx = -1; renderCues(); markCues(); updateNext();
  if (focus) { const i = cues.indexOf(focus), row = $("#cues").children[i]; if (row) { row.scrollIntoView({ block: "nearest" }); const ta = row.querySelector("textarea"); if (ta) ta.focus({ preventScroll: true }); } }
}
const blank = (start, end) => ({ start: r2(start), end: r2(end), text: "", changes: [], bad: false });
function addAfter(i) {
  snapshot(); const c = cues[i], next = cues[i + 1];
  const start = c.end, end = next && next.start - start >= 0.3 ? Math.min(start + 2, next.start) : start + 1.5;
  const fresh = blank(start, end); cues.splice(i + 1, 0, fresh); structureChanged(fresh);
}
function addAtPlayhead() {
  if (!cur) return; snapshot();
  const t = video.currentTime || 0, next = cues.find((c) => c.start > t);
  const end = next && next.start - t >= 0.3 ? Math.min(t + 2, next.start) : t + 1.5;
  const fresh = blank(t, end); cues.push(fresh); structureChanged(fresh);
}
function splitAt(i, ta) {
  const c = cues[i], text = c.text; let pos = ta.selectionStart;
  if (!(pos > 0 && pos < text.length)) { pos = text.lastIndexOf(" ", Math.floor(text.length / 2)); if (pos <= 0) { toast(tr("t_split_bad")); return; } }
  const a = text.slice(0, pos).trim(), b = text.slice(pos).trim(); if (!a || !b) { toast(tr("t_split_bad")); return; }
  const t = video.currentTime, mid = t > c.start + 0.2 && t < c.end - 0.2 ? t : c.start + (c.end - c.start) * a.length / (a.length + b.length);
  snapshot();
  const second = { ...c, start: r2(mid), text: b, changes: [] }; c.end = r2(mid); c.text = a;
  cues.splice(i + 1, 0, second); structureChanged(second);
}
function mergeNext(i) {
  const c = cues[i], n = cues[i + 1]; if (!n) return; snapshot();
  c.text = `${c.text} ${n.text}`.trim(); c.end = Math.max(c.end, n.end); c.bad = c.bad || n.bad; cues.splice(i + 1, 1); structureChanged(c);
}
function swapText(i, j) {
  if (!cues[j]) return; snapshot();
  const a = cues[i], b = cues[j]; [a.text, b.text] = [b.text, a.text]; [a.bad, b.bad] = [b.bad, a.bad]; structureChanged(b);
}
function removeAt(i) { snapshot(); cues.splice(i, 1); structureChanged(null); }
function setTime(i, key, value) {
  const c = cues[i], v = Math.max(0, Number(value)); if (!Number.isFinite(v)) return;
  snapshot(); c[key] = r2(v);
  if (key === "start" && c.end <= c.start) c.end = r2(c.start + 0.5);
  if (key === "end" && c.end <= c.start) c.start = r2(Math.max(0, c.end - 0.5));
  structureChanged(c);
}
function rowTools(c, i, ta) {
  const b = (label, key, onclick, cls = "") => el("button", { type: "button", class: cls, title: tr(key), "aria-label": tr(key), onclick }, label);
  const num = (key, field) => el("input", { type: "number", class: "tnum", step: "0.1", min: "0", title: tr(key), "aria-label": tr(key), value: c[field].toFixed(2),
    onchange: (e) => setTime(i, field, e.target.value) });
  return el("div", { class: "tools" }, num("tl_start", "start"), b("⇤", "tl_now_start", () => setTime(i, "start", video.currentTime)),
    num("tl_end", "end"), b("⇥", "tl_now_end", () => setTime(i, "end", video.currentTime)), el("span", { class: "sep" }),
    b("＋", "tl_add", () => addAfter(i)), b("✂", "tl_split", () => splitAt(i, ta)), b("⤵", "tl_merge", () => mergeNext(i)),
    b("▲", "tl_up", () => swapText(i, i - 1)), b("▼", "tl_down", () => swapText(i, i + 1)), b("🗑", "tl_del", () => removeAt(i), "danger"));
}
$("#t-add").onclick = addAtPlayhead;
$("#t-undo").onclick = () => {
  const last = undoStack.pop(); if (!last) { toast(tr("t_nothing")); return; }
  cues = JSON.parse(last); dirty = true; again.clear(); updateAgain(); dubPlan = null; redoMarks.clear(); activeIdx = -1;
  renderCues(); markCues(); updateNext(); $("#t-undo").disabled = !undoStack.length;
};
function fillShiftScope() {
  const s = $("#t-shift-scope"); const was = s.value; s.replaceChildren(...[["all", tr("t_all")], ["from", tr("t_from")]].map(([v, t]) => el("option", { value: v }, t))); if (was) s.value = was;
}
$("#t-shift-go").onclick = () => {
  const d = Number($("#t-shift-sec").value); if (!Number.isFinite(d) || d === 0) { toast(tr("t_shift_bad")); return; }
  const from = $("#t-shift-scope").value === "from" ? Math.max(activeIdx, 0) : 0; snapshot();
  cues.forEach((c, k) => { if (k >= from) { c.start = r2(Math.max(0, c.start + d)); c.end = r2(Math.max(c.start + 0.1, c.end + d)); } });
  structureChanged(null);
};
$("#t-import").onclick = () => $("#t-file").click();
$("#t-file").onchange = async (e) => {
  const f = e.target.files[0]; e.target.value = ""; if (!f || !cur) return;
  if (!confirm(tr("t_import_confirm"))) return;
  try {
    if (dirty) await saveCues(true);
    await api(`/api/jobs/${cur.id}/importsrt?lang=${cueLang}`, { method: "POST", body: f });
    undoStack.length = 0; toast(tr("t_imported")); await loadJobs(); await openAudit(cur.id, cueLang);
  } catch (err) { toast(err.message); }
};
// The download always gives what you see: unsaved edits are saved first.
$("#audit-dl").addEventListener("click", async (e) => {
  if (!dirty) return; e.preventDefault(); const href = e.currentTarget.href; await saveCues(true); window.location.href = href;
});
async function saveCues(quiet) {
  try {
    if (cues.some((c) => !c.text.trim())) { cues = cues.filter((c) => c.text.trim()); cues.forEach((c) => { c.changes = []; }); again.clear(); updateAgain(); dubPlan = null; redoMarks.clear(); renderCues(); updateNext(); }
    const r = await api(`/api/jobs/${cur.id}/cues?lang=${cueLang}`, { method: "PUT", body: JSON.stringify({ cues: cues.map(({ start, end, text }) => ({ start, end, text })) }) });
    dirty = false;
    refreshBad();
    if (cueLang === "en") { delete plans[cur.id]; try { dubPlan = await api(`/api/jobs/${cur.id}/dubplan`); markCues(); } catch (e) { /* plan unavailable */ } }
    if (!quiet) { const s = $("#saved"); s.hidden = false; setTimeout(() => (s.hidden = true), 1800); showSuggestions(r.suggestions || []); }
  } catch (e) { toast(tr("failed") + ": " + e.message); }
}
function showSuggestions(list) {
  const box = $("#suggest"); box.replaceChildren(); box.hidden = !list.length; if (!list.length) return;
  box.append(el("b", {}, tr("suggest")));
  const wrap = el("div", { class: "chips" }); box.append(wrap);
  list.forEach((s) => wrap.append(el("button", { class: "chip add ar", onclick: async (e) => {
    try { await api("/api/terms/add", { method: "POST", body: JSON.stringify(s) }); e.target.remove(); toast(tr("added")); if (!wrap.children.length) box.hidden = true; }
    catch (err) { toast(err.message); } } }, `${s.before} = ${s.after}`)));
}
window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });

// ---------------------------------------------------------------- start
(async function init() {
  applyTheme(); applyLang();
  try { info = await api("/api/info"); } catch (e) { info = null; }
  if (info && info.settings && info.settings.sub_style) subStyle = { ...STYLE_DEFAULT, ...info.settings.sub_style };
  applyStyle();
  renderEngine(); renderSettings();
  await loadModels();
  await loadJobs();
  setInterval(loadJobs, 8000); // a safety net in case a live connection dropped
})();
