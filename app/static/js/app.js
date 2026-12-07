const I18N = {
    ar: {
        brand: "بوابة MDD AI",
        subtitle: "منصة التحكم",
        nav_overview: "لوحة القيادة",
        nav_channels: "القنوات",
        nav_models: "النماذج",
        nav_routing: "محرك التوجيه",
        nav_monitor: "المراقبة الحية",
        nav_usage: "الاستخدام",
        nav_traffic: "السجل والمراقبة",
        nav_playground: "المختبر",
        nav_tokens: "المفاتيح",
        nav_settings: "الإعدادات",
        copy_endpoint: "نسخ رابط API",
        copied: "تم النسخ",
        engine_status: "المحرك المباشر",
        online: "متصل",
        offline: "غير متصل",
        refresh: "تحديث فوري",
        // Overview
        ov_capacity: "الطاقة اليومية الإجمالية",
        ov_active_ch: "قنوات نشطة من",
        ov_remaining: "الرصيد المتبقي لليوم",
        ov_avail_pct: "نسبة التوفر",
        ov_tokens_saved: "التوكنات والقيمة الموفرة",
        ov_input: "مدخلات",
        ov_output: "مخرجات",
        ov_ops_success: "العمليات ونسبة النجاح",
        ov_success: "نجاح",
        ov_success_rate: "نسبة النجاح",
        ov_avg_latency: "متوسط الاستجابة",
        ov_hourly_title: "حركة الطلبات خلال اليوم",
        ov_hourly_sub: "توزيع الطلبات والتوكنات على مدار ساعات اليوم",
        ov_active_hours: "ساعات نشطة",
        ov_no_hourly: "لا توجد بيانات ساعات كافية لليوم حتى الآن.",
        ov_top_models: "النماذج الأكثر استخداماً",
        ov_top_models_sub: "توزيع العمليات حسب كل نموذج اليوم",
        ov_routing_sys: "آلية التوجيه",
        ov_req_unit: "طلب",
        // Smart Router Widget
        sr_title: "محرك التوجيه الذكي (mdd-auto)",
        sr_sub: "قرارات التوجيه اللحظية والتعافي التلقائي خلال 24 ساعة",
        sr_active: "نشط",
        sr_reset_cb: "تصفير الدوائر",
        sr_decisions: "قرارات التوجيه (24h)",
        sr_avg_ms: "متوسط زمن القرار",
        sr_failovers: "عمليات التعافي (Failover)",
        sr_last_model: "آخر نموذج مُختار",
        sr_last_reason: "سبب القرار",
        sr_none: "لا توجد قرارات بعد",
        sr_top_routed: "أكثر النماذج توجيهاً عبر mdd-auto",
        sr_circuits: "الدوائر المفتوحة (Circuit)",
        sr_health_title: "صحة النماذج وزمن أول توكن (Circuit Breaker & TTFT)",
        sr_col_model: "النموذج",
        sr_col_state: "حالة الدائرة",
        sr_col_ttft: "متوسط TTFT",
        sr_col_stats: "نجاح / فشل",
        sr_no_health: "لم تُسجل قياسات TTFT بعد — ستظهر تلقائياً مع أول طلب.",
        sr_open_console: "فتح لوحة التوجيه",
        sr_log_title: "سجل قرارات التوجيه الذكي",
        sr_col_req: "المطلوب",
        sr_col_res: "النموذج المختار",
        sr_col_reason: "سبب القرار",
        sr_col_dec_ms: "زمن القرار",
        sr_col_outcome: "النتيجة",
        sr_no_logs: "لا توجد قرارات توجيه مسجلة تطابق الفلتر.",
        tr_err_all_codes: "كل الأكواد",
        tr_err_total: "إجمالي الأخطاء",
        tr_live: "مباشر (5ث)",
        us_prev_day: "اليوم السابق",
        us_next_day: "اليوم التالي",
        us_day_focus: "استعراض يوم",
        us_peak_hour: "ساعة الذروة",
        us_view_day_logs: "عرض سجلات هذا اليوم",
        us_back_7d: "العودة لـ 7 أيام",
        ch_custom_prov: "مزود مخصص / Ollama (99)",
        ch_api_key: "مفتاح API",
        ch_base_url_opt: "رابط Base URL (اختياري)",
        ch_rpm_rpd: "حد الدقيقة / اليوم (RPM / RPD)",
        sr_direct: "مباشر (Direct)",
        sr_failover: "تعافٍ (Failover)",
        tr_err_429: "429 تجاوز الحد",
        tr_err_5xx: "5xx خطأ المزوّد",
        tr_err_4xx: "4xx خطأ الطلب/المصادقة",
        tr_copy_json: "نسخ JSON",
        det_quickstart: "البدء السريع (cURL)",
        det_endpoints: "أنواع الواجهات",
        det_groq_feat: "ميزات Groq المدعومة",
        det_groq_params: "معاملات التوليد (Groq)",
        det_or_params: "معاملات OpenRouter",
        det_gem_methods: "طرق Gemini",
        det_gem_defaults: "إعدادات Gemini الافتراضية",
        det_hf_pipeline: "المسار (Pipeline)",
        det_hf_lib: "المكتبة",
        det_hf_dl_likes: "التحميلات / الإعجابات",
        toast_copied_json: "تم نسخ JSON",
        toast_cb_reset: "تم تصفير جميع دوائر الحماية",
        toast_cache_cleared: "تم مسح الذاكرة المؤقتة",
        toast_reg_rebuilt: "تمت إعادة بناء سجل النماذج",
        toast_logs_pruned: "تم تنظيف السجلات القديمة",
        toast_errs_cleared: "تم مسح سجل الأخطاء",
        mon_title: "المراقبة الحية وطبوغرافيا القنوات",
        mon_sub: "تمثيل بصري (2D / 3D) لحالة كل قناة، النموذج النشط، والمستخدم الفعلي لحظياً",
        mon_live_badge: "بث مباشر",
        mon_total_ch: "إجمالي القنوات",
        mon_st_active: "نشطة الآن",
        mon_st_standby: "جاهزة",
        mon_st_isolated: "معزولة مؤقتاً",
        mon_st_disabled: "متوقفة",
        mon_flow_title: "مسار التدفق اللحظي (المستخدم ← الموجّه ← المزوّد)",
        mon_stage_users: "المستخدمون / المفاتيح",
        mon_keys_unit: "مفاتيح",
        mon_stage_provs: "المزودون (نشط/جاهز/معزول)",
        mon_cur_model: "النموذج الحالي",
        mon_cur_user: "المستخدم",
        mon_today: "اليوم",
        mon_users_title: "المستخدمون النشطون اليوم",
        mon_feed_title: "سجل الأحداث الحي",
        mon_err_1h: "أخطاء آخر ساعة",
        // Channels
        ch_title: "مصفوفة المزودين والحسابات",
        ch_sub: "الرصيد المتبقي لليوم، سقف الدقيقة اللحظي (RPM)، وتفاصيل الحسابات لكل مزود",
        ch_accounts: "حسابات",
        ch_next_reset: "التجديد القادم",
        ch_daily_rem: "المتبقي لليوم (Daily)",
        ch_min_rem: "المتبقي في الدقيقة (RPM)",
        ch_groq_tpm: "توكنات الدقيقة (Live TPM)",
        ch_accounts_list: "الحسابات المربوطة:",
        ch_test_all: "اختبار الكل",
        ch_test: "اختبار",
        ch_rr_badge: "توزيع متساوٍ (Round-Robin)",
        ch_direct_badge: "توجيه مباشر فائق السرعة",
        ch_col_id: "#ID",
        ch_col_name: "الحساب / البريد",
        ch_col_rpd: "المتبقي لليوم (RPD)",
        ch_col_rpm: "المتبقي في الدقيقة (RPM)",
        ch_col_used: "المستهلك اليوم",
        ch_col_status: "الحالة",
        ch_active: "نشط",
        ch_disabled: "معطّل",
        ch_all: "الكل",
        ch_no_match: "لا توجد قنوات مطابقة للتصفية الحالية.",
        // Models
        mod_title: "دليل النماذج والمواصفات",
        mod_sub: "ترتيب النماذج حسب الذكاء والقدرات (Tier S ⬅️ A ⬅️ B ⬅️ C) أو الأولوية التشغيلية",
        mod_sort_iq: "ترتيب الذكاء (IQ)",
        mod_sort_gw: "أولوية البوابة",
        mod_search_placeholder: "ابحث باسم النموذج أو المهارة...",
        mod_showing: "عرض",
        mod_of: "من",
        mod_all: "الكل",
        mod_col_rank: "#",
        mod_col_tier: "الفئة",
        mod_col_model: "النموذج",
        mod_col_prov: "المزود",
        mod_col_iq: "الذكاء",
        mod_col_ctx: "السياق",
        mod_col_spd: "السرعة (T/s)",
        mod_col_daily: "السقف اليومي",
        mod_col_min: "حد الدقيقة",
        mod_col_reqs: "طلبات اليوم",
        mod_col_skill: "أبرز مهارة",
        mod_no_match: "لا توجد نماذج مطابقة للتصفية الحالية.",
        // Traffic
        tr_title: "مراقب العمليات الحية",
        tr_sub: "سجل لحظي كامل للطلبات الناجحة والأخطاء المرصودة على البوابة",
        tr_search_placeholder: "ابحث باسم النموذج أو القناة...",
        tr_all: "الكل",
        tr_errors: "الأخطاء",
        tr_mode_all: "كل الأوضاع",
        tr_mode_stream: "بث مباشر",
        tr_mode_std: "قياسي",
        tr_col_status: "الحالة",
        tr_col_time: "التوقيت",
        tr_col_model: "النموذج",
        tr_col_ch: "القناة",
        tr_col_token: "المفتاح",
        tr_export_csv: "تصدير CSV",
        tr_clear_errs: "مسح الأخطاء",
        tr_col_in: "المدخلات",
        tr_col_out: "المخرجات",
        tr_col_lat: "الاستجابة",
        tr_col_type: "النوع",
        tr_err_code: "رمز الخطأ",
        tr_err_msg: "تفاصيل الخطأ",
        tr_no_logs: "لا توجد سجلات مطابقة للبحث أو التصفية الحالية.",
        tr_no_errs: "لا توجد أخطاء مسجلة مؤخراً — البوابة تعمل بسلاسة 100%!",
        // Playground
        pg_title: "المختبر التفاعلي للنماذج",
        pg_sub: "اختبر أي نموذج مباشرة وقس زمن الاستجابة الفعلي واستهلاك التوكنات",
        pg_select: "اختر النموذج:",
        pg_prompt: "نص السؤال أو الاختبار:",
        pg_placeholder: "اكتب سؤالاً أو اختباراً للنموذج...",
        pg_send: "إرسال وتجربة النموذج",
        pg_sending: "جاري الفحص المباشر...",
        pg_console: "مخرجات النموذج (Response Console)",
        pg_waiting: "جاري توجيه الطلب ومعالجته عبر البوابة...",
        pg_empty: "اختر نموذجاً واكتب رسالة واضغط إرسال لفحص استجابته اللحظية.",
        pg_actual_model: "النموذج الفعلي",
        pg_tokens_label: "توكن",
        // Usage Page
        us_title: "تحليلات الاستخدام والتوفير",
        us_sub: "تتبع استهلاك الطلبات والتوكنات والوفورات المالية الحقيقية عبر الزمن",
        us_1d: "اليوم",
        us_7d: "7 أيام",
        us_30d: "30 يوماً",
        us_total_reqs: "إجمالي الطلبات",
        us_total_tokens: "إجمالي التوكنات",
        us_saved_usd: "الوفورات المرجعية",
        us_saved_sub: "محسوبة حسب تسعيرة كل نموذج الرسمية",
        us_router_decisions: "قرارات mdd-auto",
        us_timeline_title: "الخط الزمني للطلبات",
        us_timeline_sub: "توزيع الطلبات على مدار الفترة المختارة",
        us_by_provider: "الاستهلاك حسب المزود",
        us_by_provider_sub: "الطلبات والوفورات لكل مزود",
        us_by_model: "تفصيل الاستهلاك حسب النموذج",
        us_col_reqs: "الطلبات",
        us_col_saved: "التوفير ($)",
        us_no_data: "لا توجد بيانات استخدام مسجلة في هذه الفترة.",
        us_pick_day: "متابعة يوم محدد",
        us_metric_reqs: "الطلبات",
        us_metric_toks: "التوكنات",
        us_by_channel: "توزيع الاستخدام حسب القناة / الحساب",
        us_avg_tok_req: "متوسط توكن/طلب",
        tr_prev: "السابق",
        tr_next: "التالي",
        tr_page: "صفحة",
        tr_total_toks: "إجمالي التوكنات",
        // Detail Views
        det_back: "← عودة",
        det_copy_curl: "نسخ cURL",
        det_test_pg: "اختبار في المختبر",
        det_dev_prov: "المطور والمزود",
        det_arch_ctx: "السياق والمعاملات",
        det_speed_health: "السرعة والصحة الحية",
        det_usage_7d: "الاستخدام (آخر 7 أيام)",
        det_caps_title: "القدرات والمواصفات الرسمية",
        det_license: "الترخيص",
        det_release: "تاريخ الإصدار",
        det_modality: "الوسائط",
        det_ref_price: "التسعير المرجعي",
        det_channels_title: "القنوات المشغّلة للنموذج",
        det_recent_logs: "أحدث الطلبات على هذا النموذج",
        det_tab_overview: "الهوية والقدرات",
        det_tab_params: "المعاملات والربط",
        det_tab_pricing: "التسعير والمزودون",
        det_tab_raw: "البيانات الخام (JSON)",
        det_family: "العائلة",
        det_tokenizer: "المُرمّز",
        det_cutoff: "حد المعرفة",
        det_open_weights: "أوزان مفتوحة",
        det_hf_stats: "إحصائيات Hugging Face",
        det_models_dev: "توفر النموذج في models.dev",
        det_loading_raw: "جاري تحميل البيانات الخام...",
        // Channels CRUD, Tokens & Settings
        ch_add: "+ إضافة قناة",
        ch_add_title: "إضافة قناة / مفتاح مزود جديد",
        ch_edit_title: "تعديل بيانات القناة",
        save: "حفظ",
        cancel: "إلغاء",
        edit: "تعديل",
        delete: "حذف",
        actions: "إجراءات",
        tok_title: "مفاتيح العملاء (API Keys)",
        tok_sub: "إنشاء وإدارة مفاتيح الوصول لأدواتك ومتابعة استهلاك كل أداة",
        tok_add: "+ مفتاح جديد",
        tok_new_title: "إنشاء مفتاح عميل جديد",
        tok_name_label: "اسم التطبيق / الأداة",
        tok_name_ph: "مثال: OpenCode أو n8n",
        tok_models_label: "النماذج المسموحة (اختياري)",
        tok_col_name: "الاسم",
        tok_col_key: "المفتاح",
        tok_col_models: "النماذج المسموحة",
        tok_col_tokens: "التوكنات",
        tok_empty: "لا توجد مفاتيح عملاء بعد — تعمل البوابة في وضع التوافق المرن.",
        set_title: "إعدادات البوابة الحية",
        set_sub: "تعديل سلوك التوجيه الذكي وقاطع الدائرة والكاش والأمان فورياً",
        set_saved_ok: "تم الحفظ وتطبيق الإعدادات",
        set_router_sec: "التوجيه الذكي (mdd-auto)",
        set_large_ctx: "حد السياق الكبير (توكن)",
        set_groq_tpm: "حد أمان Groq TPM",
        set_ttft_slow: "عتبة بطء TTFT (مللي ثانية)",
        set_cb_cache_sec: "قاطع الدائرة والكاش",
        set_cb_fails: "عدد الإخفاقات لفتح الدائرة",
        set_cb_cool: "مدة العزل (ثانية)",
        set_cache_on: "تفعيل كاش الطلبات الحتمية",
        set_cache_ttl: "مدة الكاش (ثانية)",
        set_security_sec: "الأمان والمصادقة",
        set_redact: "حجب المفاتيح السرية تلقائياً (Secret Redaction)",
        set_strict_auth: "إلزام استخدام مفتاح عميل مسجل (Strict Auth)",
        set_maint_sec: "صيانة النظام والبيانات",
        set_clear_cache: "مسح الكاش",
        set_rebuild_reg: "تحديث الميتاداتا",
        set_prune_logs: "حذف سجلات +30 يوم"
    },
    en: {
        brand: "MDD AI Gateway",
        subtitle: "Control Plane",
        nav_overview: "Overview",
        nav_channels: "Channels",
        nav_models: "Models",
        nav_routing: "Smart Router",
        nav_monitor: "Live Monitor",
        nav_usage: "Usage",
        nav_traffic: "Logs & Traffic",
        nav_playground: "Playground",
        nav_tokens: "API Keys",
        nav_settings: "Settings",
        copy_endpoint: "Copy API Endpoint",
        copied: "Copied",
        engine_status: "Direct Engine",
        online: "Online",
        offline: "Offline",
        refresh: "Refresh",
        // Overview
        ov_capacity: "Total Daily Capacity",
        ov_active_ch: "active channels of",
        ov_remaining: "Remaining Today",
        ov_avail_pct: "Availability",
        ov_tokens_saved: "Tokens & Cost Saved",
        ov_input: "Input",
        ov_output: "Output",
        ov_ops_success: "Requests & Success Rate",
        ov_success: "Success",
        ov_success_rate: "Success Rate",
        ov_avg_latency: "Avg Latency",
        ov_hourly_title: "Hourly Traffic Flow",
        ov_hourly_sub: "Requests and tokens distributed by hour today",
        ov_active_hours: "Active Hours",
        ov_no_hourly: "No hourly traffic data available yet today.",
        ov_top_models: "Top Active Models",
        ov_top_models_sub: "Request distribution by model today",
        ov_routing_sys: "Routing Strategy",
        ov_req_unit: "reqs",
        // Smart Router Widget
        sr_title: "Smart Router Engine (mdd-auto)",
        sr_sub: "Real-time routing decisions and auto-failover in the last 24h",
        sr_active: "Active",
        sr_reset_cb: "Reset Circuits",
        sr_decisions: "Routing Decisions (24h)",
        sr_avg_ms: "Avg Decision Time",
        sr_failovers: "Auto-Failovers",
        sr_last_model: "Last Resolved Model",
        sr_last_reason: "Decision Reason",
        sr_none: "No decisions recorded yet",
        sr_top_routed: "Top Models Routed by mdd-auto",
        sr_circuits: "Open Circuits",
        sr_health_title: "Model Circuit Breakers & Live TTFT",
        sr_col_model: "Model",
        sr_col_state: "Circuit State",
        sr_col_ttft: "Avg TTFT",
        sr_col_stats: "Success / Fail",
        sr_no_health: "No TTFT metrics recorded yet — will appear automatically on first request.",
        sr_open_console: "Open Router Console",
        sr_log_title: "Smart Router Decision Log",
        sr_col_req: "Requested",
        sr_col_res: "Resolved Model",
        sr_col_reason: "Reason",
        sr_col_dec_ms: "Decision",
        sr_col_outcome: "Outcome",
        sr_no_logs: "No routing decisions match the current filter.",
        tr_err_all_codes: "All Codes",
        tr_err_total: "Total Errors",
        tr_live: "Live (5s)",
        us_prev_day: "Previous Day",
        us_next_day: "Next Day",
        us_day_focus: "Inspecting Day",
        us_peak_hour: "Peak Hour",
        us_view_day_logs: "View Day Logs →",
        us_back_7d: "Back to 7d",
        ch_custom_prov: "Custom / Ollama (99)",
        ch_api_key: "API Key",
        ch_base_url_opt: "Base URL (optional)",
        ch_rpm_rpd: "RPM / RPD",
        sr_direct: "Direct",
        sr_failover: "Failover",
        tr_err_429: "429 Rate Limit",
        tr_err_5xx: "5xx Upstream",
        tr_err_4xx: "4xx Client/Auth",
        tr_copy_json: "Copy JSON",
        det_quickstart: "API Quickstart (cURL)",
        det_endpoints: "Endpoint Types",
        det_groq_feat: "Groq Supported Features",
        det_groq_params: "Groq Sampling Params",
        det_or_params: "OpenRouter Parameters",
        det_gem_methods: "Gemini Methods",
        det_gem_defaults: "Gemini Defaults",
        det_hf_pipeline: "Pipeline",
        det_hf_lib: "Library",
        det_hf_dl_likes: "Downloads / Likes",
        toast_copied_json: "Copied JSON",
        toast_cb_reset: "Circuit breakers reset",
        toast_cache_cleared: "Cache cleared",
        toast_reg_rebuilt: "Metadata rebuilt",
        toast_logs_pruned: "Old logs pruned",
        toast_errs_cleared: "Error logs cleared",
        mon_title: "Live Channel Monitor & Topology",
        mon_sub: "Interactive 2D / 3D channel rack showing live status, active model, and current user",
        mon_live_badge: "LIVE",
        mon_total_ch: "Total Channels",
        mon_st_active: "Active Now",
        mon_st_standby: "Standby",
        mon_st_isolated: "Cooldown",
        mon_st_disabled: "Stopped",
        mon_flow_title: "Real-Time Request Pipeline (Users → Router → Providers)",
        mon_stage_users: "Active Clients / Keys",
        mon_keys_unit: "keys",
        mon_stage_provs: "Providers (Active/Ready/Cooldown)",
        mon_cur_model: "Current Model",
        mon_cur_user: "Client / User",
        mon_today: "Today",
        mon_users_title: "Active Users Today",
        mon_feed_title: "Live Event Stream",
        mon_err_1h: "Errors (1h)",
        // Channels
        ch_title: "Providers & Channels Matrix",
        ch_sub: "Real-time daily remaining quota, minute RPM limits, and per-account breakdown",
        ch_accounts: "Accounts",
        ch_next_reset: "Next Reset",
        ch_daily_rem: "Daily Remaining",
        ch_min_rem: "Minute Remaining (RPM)",
        ch_groq_tpm: "Live Minute Tokens (TPM)",
        ch_accounts_list: "Connected Accounts:",
        ch_test_all: "Test All",
        ch_test: "Test",
        ch_rr_badge: "Equal Round-Robin",
        ch_direct_badge: "Direct High-Speed Routing",
        ch_col_id: "#ID",
        ch_col_name: "Account / Email",
        ch_col_rpd: "Daily Remaining (RPD)",
        ch_col_rpm: "Minute Remaining (RPM)",
        ch_col_used: "Used Today",
        ch_col_status: "Status",
        ch_active: "Active",
        ch_disabled: "Disabled",
        ch_all: "All",
        ch_no_match: "No channels match the current filter.",
        // Models
        mod_title: "Models Specifications & Ranking",
        mod_sub: "Ranked by intelligence & capabilities (Tier S → A → B → C) or operational gateway priority",
        mod_sort_iq: "Intelligence (IQ)",
        mod_sort_gw: "Gateway Priority",
        mod_search_placeholder: "Search model or skill...",
        mod_showing: "Showing",
        mod_of: "of",
        mod_all: "All",
        mod_col_rank: "#",
        mod_col_tier: "Tier",
        mod_col_model: "Model ID",
        mod_col_prov: "Provider",
        mod_col_iq: "IQ Score",
        mod_col_ctx: "Context",
        mod_col_spd: "Speed (T/s)",
        mod_col_daily: "Daily Limit",
        mod_col_min: "Minute Cap",
        mod_col_reqs: "Today Reqs",
        mod_col_skill: "Primary Skill",
        mod_no_match: "No models match the current filter.",
        // Traffic
        tr_title: "Live Traffic Inspector",
        tr_sub: "Real-time stream of gateway requests, token usage, and upstream errors",
        tr_search_placeholder: "Search model or channel...",
        tr_all: "All",
        tr_errors: "Errors",
        tr_mode_all: "All Modes",
        tr_mode_stream: "Stream",
        tr_mode_std: "Standard",
        tr_col_status: "Status",
        tr_col_time: "Time",
        tr_col_model: "Model",
        tr_col_ch: "Channel",
        tr_col_token: "Client Key",
        tr_export_csv: "Export CSV",
        tr_clear_errs: "Clear Errors",
        tr_col_in: "Input",
        tr_col_out: "Output",
        tr_col_lat: "Latency",
        tr_col_type: "Mode",
        tr_err_code: "Status",
        tr_err_msg: "Error Details",
        tr_no_logs: "No matching logs found for the current filter.",
        tr_no_errs: "No recent errors recorded — Gateway operating smoothly at 100%!",
        // Playground
        pg_title: "Interactive Model Playground",
        pg_sub: "Test any gateway model live and measure latency and token consumption",
        pg_select: "Select Model:",
        pg_prompt: "Prompt / Test Message:",
        pg_placeholder: "Enter a prompt or test query...",
        pg_send: "Send & Test Model",
        pg_sending: "Testing live...",
        pg_console: "Response Console",
        pg_waiting: "Routing and processing request through gateway...",
        pg_empty: "Select a model, write a message, and click Send to inspect live response.",
        pg_actual_model: "Resolved Model",
        pg_tokens_label: "tokens",
        // Usage Page
        us_title: "Usage & Cost Analytics",
        us_sub: "Track request volume, token consumption, and real reference savings over time",
        us_1d: "Today",
        us_7d: "7 Days",
        us_30d: "30 Days",
        us_total_reqs: "Total Requests",
        us_total_tokens: "Total Tokens",
        us_saved_usd: "Reference Savings",
        us_saved_sub: "Calculated using per-model official pricing",
        us_router_decisions: "mdd-auto Decisions",
        us_timeline_title: "Request Timeline",
        us_timeline_sub: "Traffic volume across the selected period",
        us_by_provider: "Usage by Provider",
        us_by_provider_sub: "Requests and savings per provider",
        us_by_model: "Usage Breakdown by Model",
        us_col_reqs: "Requests",
        us_col_saved: "Saved ($)",
        us_no_data: "No usage data recorded in this period.",
        us_pick_day: "Select Date",
        us_metric_reqs: "Requests",
        us_metric_toks: "Tokens",
        us_by_channel: "Usage Breakdown by Channel",
        us_avg_tok_req: "Avg tok/req",
        tr_prev: "Prev",
        tr_next: "Next",
        tr_page: "Page",
        tr_total_toks: "Total Tokens",
        // Detail Views
        det_back: "← Back",
        det_copy_curl: "Copy cURL",
        det_test_pg: "Test in Playground",
        det_dev_prov: "Developer & Provider",
        det_arch_ctx: "Context & Parameters",
        det_speed_health: "Speed & Live Health",
        det_usage_7d: "Usage (Last 7 Days)",
        det_caps_title: "Official Capabilities & Specs",
        det_license: "License",
        det_release: "Release Date",
        det_modality: "Modalities",
        det_ref_price: "Reference Price",
        det_channels_title: "Channels Serving Model",
        det_recent_logs: "Recent Requests for Model",
        det_tab_overview: "Identity & Capabilities",
        det_tab_params: "Parameters & API",
        det_tab_pricing: "Pricing & Providers",
        det_tab_raw: "Raw Metadata (JSON)",
        det_family: "Family",
        det_tokenizer: "Tokenizer",
        det_cutoff: "Knowledge Cutoff",
        det_open_weights: "Open Weights",
        det_hf_stats: "Hugging Face Stats",
        det_models_dev: "Global Providers (models.dev)",
        det_loading_raw: "Loading raw metadata...",
        // Channels CRUD, Tokens & Settings
        ch_add: "+ Add Channel",
        ch_add_title: "Add New Provider Channel",
        ch_edit_title: "Edit Channel",
        save: "Save",
        cancel: "Cancel",
        edit: "Edit",
        delete: "Delete",
        actions: "Actions",
        tok_title: "Client API Keys",
        tok_sub: "Create and manage access keys for your tools and track per-client usage",
        tok_add: "+ New API Key",
        tok_new_title: "Create New Client API Key",
        tok_name_label: "Client / App Name",
        tok_name_ph: "e.g. OpenCode or n8n",
        tok_models_label: "Allowed Models (optional)",
        tok_col_name: "Name",
        tok_col_key: "Key",
        tok_col_models: "Allowed Models",
        tok_col_tokens: "Tokens",
        tok_empty: "No client keys yet — gateway accepts any token in flexible mode.",
        set_title: "Live Gateway Settings",
        set_sub: "Tune Smart Router, Circuit Breaker, Cache, and Security in real time",
        set_saved_ok: "Settings saved and applied",
        set_router_sec: "Smart Router (mdd-auto)",
        set_large_ctx: "Large Context Threshold (tokens)",
        set_groq_tpm: "Groq Safe TPM Limit",
        set_ttft_slow: "Slow TTFT Threshold (ms)",
        set_cb_cache_sec: "Circuit Breaker & Cache",
        set_cb_fails: "Failure Threshold",
        set_cb_cool: "Cooldown Duration (sec)",
        set_cache_on: "Enable Deterministic Response Cache",
        set_cache_ttl: "Cache TTL (sec)",
        set_security_sec: "Security & Authentication",
        set_redact: "Auto-redact leaked API secrets",
        set_strict_auth: "Require registered client API key (Strict Auth)",
        set_maint_sec: "System Maintenance",
        set_clear_cache: "Clear Cache",
        set_rebuild_reg: "Rebuild Metadata",
        set_prune_logs: "Prune Logs (>30d)"
    }
};

function controlPlane(initialView = 'channels') {
    return {
        currentView: initialView,
        lang: localStorage.getItem('madad_lang') || 'ar',
        data: {},
        loading: false,
        backendOnline: false,
        trafficFilter: 'all',
        trafficMode: 'all',
        trafficSearch: '',
        trafficDate: '',
        trafficPage: 1,
        trafficLimit: 30,
        trafficData: { items: [], total: 0, page: 1, pages: 1, summary: { total_tokens: 0, avg_latency_sec: 0 } },
        trafficSortCol: 'time',
        trafficSortDir: 'desc',
        modelsFilter: 'all',
        modelsSearch: '',
        modelsSort: 'iq',
        modelsSortCol: 'rank',
        modelsSortDir: 'asc',
        channelsFilter: 'all',
        channelsSortCol: 'id',
        channelsSortDir: 'asc',
        testing: false,
        copiedEndpoint: false,
        copiedCurl: false,
        usageDays: 7,
        usageDate: '',
        usageChartMetric: 'requests',
        usageSortCol: 'requests',
        usageSortDir: 'desc',
        usageData: {},
        routingLogs: [],
        routingOutcome: 'all',
        routingSearch: '',
        monitorData: { counts: {}, providers: [], nodes: [], active_users: [], feed: [] },
        monitorStateFilter: 'all',
        monitorZoom: 1.0,
        monitorPanX: 0,
        monitorPanY: 0,
        monitorPanning: false,
        monitorPanLast: { x: 0, y: 0 },
        selectedMonitorNode: null,
        errorData: {},
        errorCodeFilter: 'all',
        selectedLog: null,
        trafficLiveTail: false,
        modelDetail: null,
        modelDetailTab: 'overview',
        modelRawJson: null,
        loadingRaw: false,
        providerDetail: null,
        showChannelModal: false,
        channelForm: { id: null, name: '', type: 24, key: '', base_url: '', tier: 'free', account_group: '', owner_label: '', models: '', priority: 10 },
        channelTests: {},
        quotaMatrix: null,
        quotaMatrixChannel: 'all',
        quotaMatrixOnlyBlocked: false,
        tokensList: [],
        showTokenForm: false,
        tokenForm: { name: '', allowed_models: '' },
        copiedKey: '',
        settingsForm: {},
        settingsSaved: false,
        toast: { visible: false, message: '', type: 'ok' },
        playground: {
            model: 'mdd-auto',
            message: 'أهلاً بك! عرف عن نفسك في جملة واحدة.',
            result: null
        },
        copyEndpoint() {
            const url = `${window.location.origin}/v1`;
            navigator.clipboard?.writeText(url).then(() => {
                this.copiedEndpoint = true;
                setTimeout(() => { this.copiedEndpoint = false; }, 1800);
            });
        },
        init() {
            this.applyLang();
            this.fetchMetrics();
            if (this.currentView === 'channels') this.fetchQuotaMatrix();
            if (this.currentView === 'usage') this.fetchUsage(this.usageDays);
            if (this.currentView === 'routing') this.fetchRoutingLogs();
            if (this.currentView === 'monitor') this.fetchMonitor();
            if (this.currentView === 'traffic') {
                this.fetchLogs(1);
                this.fetchErrors(1);
            }
            if (this.currentView === 'tokens') this.fetchTokens();
            if (this.currentView === 'settings') this.fetchSettings();
            setInterval(() => {
                this.fetchMetrics();
                if (this.currentView === 'routing') this.fetchRoutingLogs();
                if (this.currentView === 'monitor') this.fetchMonitor();
            }, 3000);
            setInterval(() => {
                if (this.currentView === 'traffic' && this.trafficLiveTail) {
                    this.refreshTrafficOrErrors(this.trafficPage || 1);
                }
            }, 5000);
        },
        t(key) {
            return (I18N[this.lang] && I18N[this.lang][key]) || key;
        },
        toggleLang() {
            this.lang = this.lang === 'ar' ? 'en' : 'ar';
            localStorage.setItem('madad_lang', this.lang);
            this.applyLang();
        },
        applyLang() {
            document.documentElement.dir = this.lang === 'ar' ? 'rtl' : 'ltr';
            document.documentElement.lang = this.lang;
        },
        switchView(viewName) {
            this.currentView = viewName;
            if (viewName === 'channels') {
                this.fetchQuotaMatrix();
            } else if (viewName === 'usage') {
                if (this.usageDate) {
                    this.fetchUsageByDate(this.usageDate);
                } else {
                    this.fetchUsage(this.usageDays || 7);
                }
            } else if (viewName === 'routing') {
                this.fetchRoutingLogs();
            } else if (viewName === 'monitor') {
                this.fetchMonitor();
            } else if (viewName === 'traffic') {
                this.refreshTrafficOrErrors(this.trafficPage || 1);
                if (this.trafficFilter !== 'errors') this.fetchErrors(1);
            } else if (viewName === 'tokens') {
                this.fetchTokens();
            } else if (viewName === 'settings') {
                this.fetchSettings();
            }
            if (viewName !== 'model_detail' && viewName !== 'provider_detail') {
                const targetUrl = viewName === 'channels' ? '/channels' : `/${viewName}`;
                if (window.location.pathname !== targetUrl) {
                    window.history.pushState({}, '', targetUrl);
                }
            }
        },
        getViewTitle() {
            switch (this.currentView) {
                case 'overview': return this.t('nav_overview');
                case 'channels': return this.t('nav_channels');
                case 'models': return this.t('nav_models');
                case 'routing': return this.t('nav_routing');
                case 'monitor': return this.t('nav_monitor');
                case 'usage': return this.t('nav_usage');
                case 'traffic': return this.t('nav_traffic');
                case 'playground': return this.t('nav_playground');
                case 'tokens': return this.t('nav_tokens');
                case 'settings': return this.t('nav_settings');
                case 'model_detail': return this.modelDetail?.id || this.t('nav_models');
                case 'provider_detail': return this.providerDetail?.name || this.t('nav_channels');
                default: return this.t('brand');
            }
        },
        fetchUsage(days = 7) {
            this.usageDays = days;
            this.usageDate = '';
            fetch(`/api/usage?days=${days}`)
                .then(r => r.json())
                .then(d => { this.usageData = d; })
                .catch(err => console.error('Usage fetch error:', err));
        },
        fetchUsageByDate(dateStr) {
            if (!dateStr) return;
            this.usageDate = dateStr;
            this.usageDays = 0;
            fetch(`/api/usage?date=${encodeURIComponent(dateStr)}`)
                .then(r => r.json())
                .then(d => { this.usageData = d; })
                .catch(err => console.error('Usage date fetch error:', err));
        },
        sortUsageModels(col) {
            if (this.usageSortCol === col) {
                this.usageSortDir = this.usageSortDir === 'asc' ? 'desc' : 'asc';
            } else {
                this.usageSortCol = col;
                this.usageSortDir = 'desc';
            }
        },
        sortedUsageModels() {
            const list = [...(this.usageData?.by_model || [])];
            const dir = this.usageSortDir === 'asc' ? 1 : -1;
            const col = this.usageSortCol;
            list.sort((a, b) => (Number(a[col] || 0) - Number(b[col] || 0)) * dir);
            return list;
        },
        openModelDetail(modelId) {
            if (!modelId) return;
            this.modelDetailTab = 'overview';
            this.modelRawJson = null;
            fetch(`/api/model/${encodeURIComponent(modelId)}`)
                .then(r => r.json())
                .then(d => {
                    this.modelDetail = d;
                    this.currentView = 'model_detail';
                })
                .catch(err => console.error('Model detail error:', err));
        },
        switchModelTab(tab) {
            this.modelDetailTab = tab;
            if (tab === 'raw' && !this.modelRawJson && this.modelDetail?.id) {
                this.loadingRaw = true;
                fetch(`/api/model-raw/${encodeURIComponent(this.modelDetail.id)}`)
                    .then(r => r.json())
                    .then(d => {
                        this.modelRawJson = JSON.stringify(d.raw || d, null, 2);
                        this.loadingRaw = false;
                    })
                    .catch(() => { this.loadingRaw = false; });
            }
        },
        openProviderDetail(providerName) {
            if (!providerName || providerName === '--') return;
            fetch(`/api/provider/${encodeURIComponent(providerName)}`)
                .then(r => r.json())
                .then(d => {
                    this.providerDetail = d;
                    this.currentView = 'provider_detail';
                })
                .catch(err => console.error('Provider detail error:', err));
        },
        copyModelCurl(modelId) {
            if (!modelId) return;
            const cmd = `curl ${window.location.origin}/v1/chat/completions -H "Authorization: Bearer sk-madad" -H "Content-Type: application/json" -d '{"model":"${modelId}","messages":[{"role":"user","content":"Hello"}]}'`;
            navigator.clipboard?.writeText(cmd).then(() => {
                this.copiedCurl = true;
                setTimeout(() => { this.copiedCurl = false; }, 1800);
            });
        },
        testModelInPlayground(modelId) {
            if (modelId) this.playground.model = modelId;
            this.playground.result = null;
            this.switchView('playground');
        },
        calcUsageBarHeight(pt) {
            const key = this.usageChartMetric === 'tokens' ? 'tokens' : 'requests';
            const val = Number((pt && pt[key]) || 0);
            const max = Math.max(...(this.usageData?.timeline?.map(b => Number(b[key] || 0)) || [1]), 5);
            return Math.max(8, Math.round((val / max) * 110));
        },
        fetchMetrics() {
            this.loading = true;
            fetch('/api/status')
                .then(r => r.json())
                .then(d => {
                    this.data = d;
                    this.backendOnline = (d.backend && d.backend.status === 'online');
                    this.loading = false;
                })
                .catch(err => {
                    console.error('Fetch error:', err);
                    this.backendOnline = false;
                    this.loading = false;
                });
        },
        runPlaygroundTest() {
            if (!this.playground.message.trim()) return;
            this.testing = true;
            this.playground.result = null;

            fetch('/api/playground', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    model: this.playground.model,
                    message: this.playground.message
                })
            })
            .then(r => r.json())
            .then(res => {
                this.playground.result = res;
                this.testing = false;
                this.fetchMetrics();
            })
            .catch(err => {
                this.playground.result = { success: false, error: err.message };
                this.testing = false;
            });
        },
        setModelsMode(mode) {
            this.modelsSort = mode;
            this.modelsSortCol = mode === 'gateway' ? 'gateway_priority' : 'rank';
            this.modelsSortDir = 'asc';
        },
        sortModels(col) {
            if (this.modelsSortCol === col) {
                this.modelsSortDir = this.modelsSortDir === 'asc' ? 'desc' : 'asc';
            } else {
                this.modelsSortCol = col;
                this.modelsSortDir = (col === 'iq_score' || col === 'context' || col === 'speed_tps' || col === 'daily_limit' || col === 'reqs_today') ? 'desc' : 'asc';
            }
        },
        filteredModels() {
            let list = [...(this.data.telemetry?.models_catalog || [])];
            if (this.modelsFilter === 'S') {
                list = list.filter(m => m.tier === 'S');
            } else if (this.modelsFilter === 'Audio') {
                list = list.filter(m => m.tier === 'Audio');
            } else if (this.modelsFilter !== 'all') {
                list = list.filter(m => m.provider === this.modelsFilter);
            }
            if (this.modelsSearch && this.modelsSearch.trim()) {
                const q = this.modelsSearch.trim().toLowerCase();
                list = list.filter(m =>
                    m.id.toLowerCase().includes(q) ||
                    (m.provider && m.provider.toLowerCase().includes(q)) ||
                    (m.skills && m.skills.some(s => s.toLowerCase().includes(q)))
                );
            }
            const tierOrder = { S: 1, A: 2, B: 3, C: 4, Audio: 5 };
            const dir = this.modelsSortDir === 'asc' ? 1 : -1;
            const col = this.modelsSortCol;

            list.sort((a, b) => {
                let va, vb;
                if (col === 'tier') {
                    va = tierOrder[a.tier] || 9;
                    vb = tierOrder[b.tier] || 9;
                } else if (col === 'context') {
                    va = this.parseContextNum(a.context);
                    vb = this.parseContextNum(b.context);
                } else if (col === 'id' || col === 'provider') {
                    va = (a[col] || '').toLowerCase();
                    vb = (b[col] || '').toLowerCase();
                    return va.localeCompare(vb) * dir;
                } else {
                    va = Number(a[col] ?? 99);
                    vb = Number(b[col] ?? 99);
                }
                return (va - vb) * dir;
            });
            return list;
        },
        sortTraffic(col) {
            if (this.trafficSortCol === col) {
                this.trafficSortDir = this.trafficSortDir === 'asc' ? 'desc' : 'asc';
            } else {
                this.trafficSortCol = col;
                this.trafficSortDir = 'desc';
            }
        },
        fetchLogs(page = 1) {
            this.trafficPage = page;
            if (this.trafficFilter === 'errors') return;
            const params = new URLSearchParams({
                page: String(page),
                limit: String(this.trafficLimit),
                provider: this.trafficFilter,
                mode: this.trafficMode,
                q: this.trafficSearch || '',
            });
            if (this.trafficDate) params.set('date', this.trafficDate);
            fetch(`/api/logs?${params.toString()}`)
                .then(r => r.json())
                .then(d => { this.trafficData = d; })
                .catch(err => console.error('Logs fetch error:', err));
        },
        fetchErrors(page = 1) {
            const params = new URLSearchParams({
                page: String(page),
                limit: String(this.trafficLimit),
                code: this.errorCodeFilter || 'all',
                q: this.trafficSearch || '',
            });
            if (this.trafficDate) params.set('date', this.trafficDate);
            fetch(`/api/errors?${params.toString()}`)
                .then(r => r.json())
                .then(d => { this.errorData = d; })
                .catch(err => console.error('Errors fetch error:', err));
        },
        refreshTrafficOrErrors(page = 1) {
            if (this.trafficFilter === 'errors') {
                this.fetchErrors(page);
            } else {
                this.fetchLogs(page);
            }
        },
        setTrafficFilter(f) {
            this.trafficFilter = f;
            this.refreshTrafficOrErrors(1);
        },
        fetchRoutingLogs() {
            const params = new URLSearchParams({
                limit: '50',
                outcome: this.routingOutcome || 'all',
                q: this.routingSearch || '',
            });
            fetch(`/api/routing-logs?${params.toString()}`)
                .then(r => r.json())
                .then(d => { this.routingLogs = d.items || []; })
                .catch(err => console.error('Routing logs fetch error:', err));
        },
        fetchMonitor() {
            fetch('/api/monitor')
                .then(r => r.json())
                .then(d => { this.monitorData = d; })
                .catch(err => console.error('Monitor fetch error:', err));
        },
        monitorGroupedByProvider() {
            const nodes = this.monitorData?.nodes || [];
            const groups = {};
            for (const ch of nodes) {
                const p = ch.provider || 'Other';
                if (!groups[p]) {
                    groups[p] = { provider: p, channels: [], total: 0, active: 0, standby: 0, isolated: 0, disabled: 0 };
                }
                groups[p].channels.push(ch);
                groups[p].total += 1;
                groups[p][ch.state] = (groups[p][ch.state] || 0) + 1;
            }
            return Object.values(groups);
        },
        monitorMapHeight() {
            const groups = this.monitorGroupedByProvider();
            let total = 48;
            for (const g of groups) {
                total += Math.max(150, g.channels.length * 42) + 28;
            }
            return Math.max(660, total + 40);
        },
        resetGameMapView() {
            this.monitorZoom = 1.0;
            this.monitorPanX = 0;
            this.monitorPanY = 0;
            this.monitorStateFilter = 'all';
        },
        startMapPan(e) {
            if (e.target.closest('[data-ch-id],[data-provider],[data-router]')) return;
            this.monitorPanning = true;
            this.monitorPanLast = { x: e.clientX, y: e.clientY };
        },
        onMapPan(e) {
            if (!this.monitorPanning) return;
            this.monitorPanX += e.clientX - this.monitorPanLast.x;
            this.monitorPanY += e.clientY - this.monitorPanLast.y;
            this.monitorPanLast = { x: e.clientX, y: e.clientY };
        },
        stopMapPan() {
            this.monitorPanning = false;
        },
        onMapWheel(e) {
            const delta = e.deltaY < 0 ? 0.1 : -0.1;
            this.monitorZoom = Math.max(0.65, Math.min(1.8, Number((this.monitorZoom + delta).toFixed(2))));
        },
        handleGameMapClick(e) {
            const chEl = e.target.closest('[data-ch-id]');
            if (chEl) {
                const cid = Number(chEl.getAttribute('data-ch-id'));
                const found = (this.monitorData?.nodes || []).find(c => c.id === cid);
                if (found) this.selectedMonitorNode = found;
                return;
            }
            const provEl = e.target.closest('[data-provider]');
            if (provEl) {
                this.openProviderDetail(provEl.getAttribute('data-provider'));
                return;
            }
            if (e.target.closest('[data-router]')) {
                this.switchView('routing');
            }
        },
        monitorGameMapSvg() {
            const h = this.monitorMapHeight();
            const cy = Math.round(h / 2);
            const users = (this.monitorData?.active_users || []).slice(0, 5);
            const groups = this.monitorGroupedByProvider();
            const esc = (s) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

            let svg = `<svg class="w-full h-full" viewBox="0 0 1100 ${h}" preserveAspectRatio="xMidYMid meet">
                <defs>
                    <linearGradient id="riverActive" x1="0%" y1="0%" x2="100%" y2="0%">
                        <stop offset="0%" stop-color="#2E86DE" />
                        <stop offset="50%" stop-color="#48DBFB" />
                        <stop offset="100%" stop-color="#10AC84" />
                    </linearGradient>
                    <filter id="handDrawn" x="-10%" y="-10%" width="120%" height="120%">
                        <feTurbulence type="fractalNoise" baseFrequency="0.045" numOctaves="3" seed="7" result="noise" />
                        <feDisplacementMap in="SourceGraphic" in2="noise" scale="5" xChannelSelector="R" yChannelSelector="G" />
                    </filter>
                    <filter id="spriteShadow" x="-20%" y="-20%" width="140%" height="140%">
                        <feDropShadow dx="0" dy="6" stdDeviation="4" flood-color="#0F172A" flood-opacity="0.55" />
                    </filter>
                </defs>
                <image href="/static/img/game_map_terrain.jpg" x="0" y="0" width="1100" height="${h}" preserveAspectRatio="xMidYMid slice" />
            `;

            // 1. User Outpost Camps (Real 2D Sprites) + Organic Sandy Roads -> Central Router Castle
            const uStep = 104;
            const uStart = Math.round(cy - ((users.length - 1) * uStep) / 2);
            users.forEach((u, idx) => {
                const uy = uStart + idx * uStep;
                const path = `M 122 ${uy} C 175 ${uy}, 190 ${cy}, 228 ${cy}`;
                svg += `
                    <g filter="url(#handDrawn)">
                        <path d="${path}" fill="none" stroke="#4D5E24" stroke-width="22" stroke-linecap="round" />
                        <path d="${path}" fill="none" stroke="#DFC78B" stroke-width="15" stroke-linecap="round" />
                    </g>
                    <path d="${path}" fill="none" stroke="#B89B5E" stroke-width="3.5" stroke-linecap="round" class="mdd-river-slow" />
                    <g transform="translate(88, ${uy})">
                        <ellipse cx="0" cy="22" rx="32" ry="10" fill="#1A2E12" fill-opacity="0.45" />
                        <image href="/static/img/sprites/user_camp.png" x="-38" y="-34" width="76" height="64" filter="url(#spriteShadow)" />
                        <text x="0" y="42" fill="#FEF3C7" font-size="11" font-family="JetBrains Mono, monospace" font-weight="bold" text-anchor="middle" stroke="#1E140B" stroke-width="3.5" paint-order="stroke">${esc(u.user)}</text>
                        <text x="0" y="54" fill="#A7F3D0" font-size="9.5" font-family="JetBrains Mono, monospace" text-anchor="middle" stroke="#1E140B" stroke-width="3" paint-order="stroke">${u.requests} req</text>
                    </g>
                `;
            });

            // 2. Flowing Water Canals (Channels) + Top-Down Provider Buildings
            let curY = 48;
            const hqX = 314;
            const pumpX = 560;
            const bldX = 925;

            for (const g of groups) {
                const n = g.channels.length;
                const blockH = Math.max(150, n * 42);
                const step = blockH / Math.max(1, n);
                const bldY = Math.round(curY + blockH / 2);
                const pName = g.provider;
                const isGem = pName.includes('Gemini');
                const isGroq = pName.includes('Groq');
                const brandCol = isGem ? '#3B82F6' : (isGroq ? '#F97316' : '#8B5CF6');
                const statusCol = g.active > 0 ? '#10B981' : (g.isolated === n ? '#F59E0B' : brandCol);

                g.channels.forEach((ch, idx) => {
                    const py = Math.round(curY + step * (idx + 0.5));
                    const st = ch.state;
                    const dim = (this.monitorStateFilter === 'all' || this.monitorStateFilter === st) ? 1 : 0.16;
                    const p1 = `M ${hqX} ${cy} C 415 ${cy}, 435 ${py}, ${pumpX} ${py}`;
                    const p2 = `M ${pumpX} ${py} C 700 ${py}, 770 ${bldY}, ${bldX - 54} ${bldY}`;

                    const bankCol = st === 'disabled' ? '#5C4033' : (st === 'isolated' ? '#78350F' : '#1B4F72');
                    const waterCol = st === 'active' ? 'url(#riverActive)' : (st === 'isolated' ? '#F59E0B' : (st === 'disabled' ? '#A68B6B' : '#3498DB'));
                    const waterOp = st === 'disabled' ? 0.55 : 0.92;

                    const stText = st === 'active' ? 'BUSY' : (st === 'isolated' ? `${ch.cooldown_rem_sec}s` : (st === 'disabled' ? 'STOP' : ''));
                    const stColor = st === 'active' ? '#6EE7B7' : (st === 'isolated' ? '#FDE68A' : '#FCA5A5');
                    const modShort = esc((ch.current_model && ch.current_model !== '--') ? ch.current_model : ch.name);

                    svg += `
                        <g opacity="${dim}" data-ch-id="${ch.id}" style="cursor:pointer;">
                            <g filter="url(#handDrawn)">
                                <path d="${p1}" fill="none" stroke="${bankCol}" stroke-width="17" stroke-linecap="round" />
                                <path d="${p1}" fill="none" stroke="${waterCol}" stroke-opacity="${waterOp}" stroke-width="${st === 'active' ? 11 : 8.5}" stroke-linecap="round" />
                                <path d="${p2}" fill="none" stroke="${bankCol}" stroke-width="17" stroke-linecap="round" />
                                <path d="${p2}" fill="none" stroke="${waterCol}" stroke-opacity="${waterOp}" stroke-width="${st === 'active' ? 11 : 8.5}" stroke-linecap="round" />
                            </g>
                            ${st === 'active' ? `<path d="${p1}" fill="none" stroke="#E0F2FE" stroke-width="3" stroke-linecap="round" class="mdd-river-flow" />` : ''}
                            ${st === 'active' ? `<path d="${p2}" fill="none" stroke="#E0F2FE" stroke-width="3" stroke-linecap="round" class="mdd-river-flow" />` : ''}

                            <!-- Wooden Plank Bridge over the River -->
                            <g transform="translate(${pumpX}, ${py})">
                                <rect x="-14" y="-13" width="28" height="26" rx="3" fill="#8B5A2B" stroke="#3E2411" stroke-width="2" />
                                <line x1="-7" y1="-12" x2="-7" y2="12" stroke="#5C3A1B" stroke-width="1.5" />
                                <line x1="0" y1="-12" x2="0" y2="12" stroke="#5C3A1B" stroke-width="1.5" />
                                <line x1="7" y1="-12" x2="7" y2="12" stroke="#5C3A1B" stroke-width="1.5" />
                                <circle cx="0" cy="0" r="8.5" fill="#1E293B" stroke="${st === 'active' ? '#10B981' : (st === 'isolated' ? '#F59E0B' : (st === 'disabled' ? '#EF4444' : '#38BDF8'))}" stroke-width="2" />
                                <text x="0" y="3.5" fill="#FFFFFF" font-size="9.5" font-family="JetBrains Mono, monospace" font-weight="bold" text-anchor="middle">${ch.id}</text>
                                <text x="20" y="3.5" fill="#FEF3C7" font-size="10.5" font-family="JetBrains Mono, monospace" stroke="#1E140B" stroke-width="3.5" paint-order="stroke">${esc(modShort.slice(0, 22))}</text>
                                ${stText ? `<text x="178" y="3.5" fill="${stColor}" font-size="9.5" font-family="JetBrains Mono, monospace" font-weight="bold" stroke="#1E140B" stroke-width="3.5" paint-order="stroke">${stText}</text>` : ''}
                            </g>
                        </g>
                    `;
                });

                // Real Hand-Drawn 2D Cartoon Provider Castle Sprite
                const spriteImg = isGem
                    ? '/static/img/sprites/gemini_citadel.png'
                    : (isGroq ? '/static/img/sprites/groq_forge.png' : '/static/img/sprites/openrouter_tower.png');
                const sw = isGem ? 96 : (isGroq ? 108 : 84);
                const sh = isGem ? 122 : (isGroq ? 114 : 128);

                svg += `
                    <g transform="translate(${bldX}, ${bldY})" data-provider="${esc(pName)}" style="cursor:pointer;">
                        <ellipse cx="0" cy="${Math.round(sh/2 - 12)}" rx="48" ry="14" fill="#1A2E12" fill-opacity="0.48" />
                        <image href="${spriteImg}" x="${-Math.round(sw/2)}" y="${-Math.round(sh/2)}" width="${sw}" height="${sh}" filter="url(#spriteShadow)" />
                        <text x="0" y="${Math.round(sh/2 + 12)}" fill="#FEF3C7" font-size="12" font-family="Inter, sans-serif" font-weight="700" text-anchor="middle" stroke="#1E140B" stroke-width="3.5" paint-order="stroke">${esc(pName)}</text>
                        <text x="0" y="${Math.round(sh/2 + 26)}" fill="#A7F3D0" font-size="10" font-family="JetBrains Mono, monospace" text-anchor="middle" stroke="#1E140B" stroke-width="3" paint-order="stroke">${g.active} / ${g.standby} / ${g.isolated + g.disabled}</text>
                    </g>
                `;
                curY += blockH + 28;
            }

            // 3. Central Stone Router Castle Sprite
            const lastMod = esc(this.data?.smart_router?.last_resolved || 'mdd-auto');
            const decMs = this.data?.smart_router?.avg_decision_ms || 0;
            svg += `
                <g data-router="1" transform="translate(270, ${cy})" style="cursor:pointer;">
                    <ellipse cx="0" cy="42" rx="52" ry="15" fill="#1A2E12" fill-opacity="0.5" />
                    <image href="/static/img/sprites/router_castle.png" x="-58" y="-58" width="116" height="112" filter="url(#spriteShadow)" />
                    <text x="0" y="66" fill="#FEF3C7" font-size="11" font-family="JetBrains Mono, monospace" font-weight="bold" text-anchor="middle" stroke="#1E140B" stroke-width="3.5" paint-order="stroke">ROUTER HQ</text>
                    <text x="0" y="80" fill="#BAE6FD" font-size="10" font-family="JetBrains Mono, monospace" text-anchor="middle" stroke="#1E140B" stroke-width="3" paint-order="stroke">${lastMod.slice(0, 16)} · ${decMs}ms</text>
                </g>
            `;

            return svg + '</svg>';
        },
        formatAgo(sec) {
            if (sec === null || sec === undefined) return '--';
            const s = Number(sec);
            if (s < 60) return `${s}s`;
            if (s < 3600) return `${Math.floor(s / 60)}m`;
            return `${Math.floor(s / 3600)}h`;
        },
        copySelectedLog() {
            if (!this.selectedLog) return;
            navigator.clipboard?.writeText(JSON.stringify(this.selectedLog, null, 2))
                .then(() => this.showToast(this.t('toast_copied_json')));
        },
        loadRequestTrace(reqId) {
            if (!reqId) return;
            fetch(`/api/trace/${encodeURIComponent(reqId)}`)
                .then(r => r.json())
                .then(d => { this.selectedLog = { kind: 'trace', ...d }; });
        },
        todayDateStr() {
            const d = new Date();
            const m = String(d.getMonth() + 1).padStart(2, '0');
            const day = String(d.getDate()).padStart(2, '0');
            return `${d.getFullYear()}-${m}-${day}`;
        },
        stepUsageDay(delta) {
            const base = this.usageDate || this.todayDateStr();
            const dt = new Date(`${base}T00:00:00`);
            dt.setDate(dt.getDate() + delta);
            const m = String(dt.getMonth() + 1).padStart(2, '0');
            const day = String(dt.getDate()).padStart(2, '0');
            this.fetchUsageByDate(`${dt.getFullYear()}-${m}-${day}`);
        },
        goToTrafficDate(dateStr) {
            this.trafficDate = dateStr || '';
            this.trafficFilter = 'all';
            this.switchView('traffic');
        },
        filteredLogs() {
            const source = (this.trafficData && Array.isArray(this.trafficData.items) && this.trafficData.total !== undefined)
                ? this.trafficData.items
                : (this.data.telemetry?.recent_logs || []);
            let logs = [...source];
            const dir = this.trafficSortDir === 'asc' ? 1 : -1;
            const col = this.trafficSortCol;
            logs.sort((a, b) => {
                if (col === 'time') {
                    return (a.time || '').localeCompare(b.time || '') * dir;
                }
                return (Number(a[col] || 0) - Number(b[col] || 0)) * dir;
            });
            return logs;
        },
        exportUsageCsv() {
            const rows = this.sortedUsageModels();
            const header = 'model,provider,requests,prompt_tokens,completion_tokens,avg_latency_sec,saved_usd\n';
            const body = rows.map(r =>
                [r.model, r.provider, r.requests, r.prompt_tokens, r.completion_tokens, r.avg_latency_sec, r.saved_usd]
                    .map(v => `"${String(v).replace(/"/g, '""')}"`).join(',')
            ).join('\n');
            const blob = new Blob([header + body], { type: 'text/csv;charset=utf-8;' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `mdd_usage_${this.usageDate || (this.usageDays + 'd')}.csv`;
            a.click();
            URL.revokeObjectURL(url);
        },
        sortChannels(col) {
            if (this.channelsSortCol === col) {
                this.channelsSortDir = this.channelsSortDir === 'asc' ? 'desc' : 'asc';
            } else {
                this.channelsSortCol = col;
                this.channelsSortDir = col === 'id' ? 'asc' : 'desc';
            }
        },
        toggleChannelStatus(channelId) {
            fetch(`/api/channels/${channelId}/toggle`, { method: 'POST' })
                .then(r => r.json())
                .then(() => this.fetchMetrics())
                .catch(err => console.error('Channel toggle error:', err));
        },
        openChannelModal(ch = null) {
            if (ch) {
                this.channelForm = {
                    id: ch.id, name: ch.name, type: ch.type || 24, key: '',
                    base_url: ch.base_url || '', tier: ch.tier || 'free',
                    account_group: ch.account_group || '', owner_label: ch.owner_label || '',
                    models: ch.models || '', priority: ch.priority || 10
                };
            } else {
                this.channelForm = {
                    id: null, name: '', type: 24, key: '', base_url: '',
                    tier: 'free', account_group: '', owner_label: '', models: '', priority: 10
                };
            }
            this.showChannelModal = true;
        },
        saveChannel() {
            const isEdit = !!this.channelForm.id;
            const url = isEdit ? `/api/channels/${this.channelForm.id}` : '/api/channels';
            const method = isEdit ? 'PUT' : 'POST';
            fetch(url, {
                method,
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(this.channelForm)
            })
                .then(r => r.json())
                .then(() => {
                    this.showChannelModal = false;
                    this.fetchMetrics();
                })
                .catch(err => console.error('Save channel error:', err));
        },
        deleteChannel(channelId) {
            fetch(`/api/channels/${channelId}`, { method: 'DELETE' })
                .then(() => this.fetchMetrics())
                .catch(err => console.error('Delete channel error:', err));
        },
        testChannel(channelId) {
            this.channelTests = { ...this.channelTests, [channelId]: { loading: true } };
            fetch(`/api/channels/${channelId}/test`, { method: 'POST' })
                .then(r => r.json())
                .then(res => {
                    const label = res.success ? `OK ${res.latency_ms}ms` : `ERR ${res.status_code || ''}`;
                    this.channelTests = { ...this.channelTests, [channelId]: { loading: false, label } };
                })
                .catch(() => {
                    this.channelTests = { ...this.channelTests, [channelId]: { loading: false, label: 'ERR' } };
                });
        },
        fetchTokens() {
            fetch('/api/tokens')
                .then(r => r.json())
                .then(d => { this.tokensList = d.tokens || []; })
                .catch(err => console.error('Tokens fetch error:', err));
        },
        openNewTokenModal() {
            this.tokenForm = { name: '', allowed_models: '' };
            this.showTokenForm = !this.showTokenForm;
        },
        createToken() {
            if (!this.tokenForm.name.trim()) return;
            fetch('/api/tokens', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(this.tokenForm)
            })
                .then(r => r.json())
                .then(() => {
                    this.showTokenForm = false;
                    this.fetchTokens();
                })
                .catch(err => console.error('Create token error:', err));
        },
        toggleToken(tokenId) {
            fetch(`/api/tokens/${tokenId}/toggle`, { method: 'POST' })
                .then(() => this.fetchTokens());
        },
        deleteToken(tokenId) {
            fetch(`/api/tokens/${tokenId}`, { method: 'DELETE' })
                .then(() => this.fetchTokens());
        },
        copyText(txt, tag) {
            navigator.clipboard?.writeText(txt).then(() => {
                this.copiedKey = tag;
                setTimeout(() => { this.copiedKey = ''; }, 1500);
            });
        },
        fetchSettings() {
            fetch('/api/settings')
                .then(r => r.json())
                .then(d => { this.settingsForm = d; })
                .catch(err => console.error('Settings fetch error:', err));
        },
        saveSettings() {
            fetch('/api/settings', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(this.settingsForm)
            })
                .then(r => r.json())
                .then(d => {
                    if (d.settings) this.settingsForm = d.settings;
                    this.settingsSaved = true;
                    this.showToast(this.t('set_saved_ok'));
                    setTimeout(() => { this.settingsSaved = false; }, 2000);
                })
                .catch(err => console.error('Settings save error:', err));
        },
        showToast(message, type = 'ok') {
            this.toast = { visible: true, message, type };
            setTimeout(() => { this.toast.visible = false; }, 2500);
        },
        resetCircuits() {
            fetch('/api/system/reset-circuits', { method: 'POST' })
                .then(r => r.json())
                .then(() => {
                    this.fetchMetrics();
                    if (this.currentView === 'channels') this.fetchQuotaMatrix();
                    this.showToast(this.t('toast_cb_reset'));
                });
        },
        fetchQuotaMatrix() {
            fetch('/api/quotas/matrix')
                .then(r => r.json())
                .then(d => { this.quotaMatrix = d; })
                .catch(err => console.error('Quota matrix error:', err));
        },
        syncQuotasNow() {
            fetch('/api/quotas/sync', { method: 'POST' })
                .then(r => r.json())
                .then(d => {
                    if (d.matrix) this.quotaMatrix = d.matrix;
                    this.fetchMetrics();
                    this.showToast(`Synced quotas (${d.openrouter_channels || 0} OR keys)`);
                })
                .catch(err => console.error('Quota sync error:', err));
        },
        resetQuotaStates(channelId = null, modelId = null, includeDaily = false) {
            fetch('/api/quotas/reset-state', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ channel_id: channelId, model_id: modelId, include_daily: includeDaily })
            })
                .then(r => r.json())
                .then(d => {
                    this.fetchQuotaMatrix();
                    this.fetchMetrics();
                    this.showToast(`Reset ${d.cleared || 0} quota state(s)`);
                })
                .catch(err => console.error('Quota reset error:', err));
        },
        filteredQuotaMatrixRows() {
            const rows = [];
            for (const ch of (this.quotaMatrix?.channels || [])) {
                if (this.quotaMatrixChannel !== 'all' && String(ch.id) !== String(this.quotaMatrixChannel)) continue;
                for (const m of (ch.models || [])) {
                    if (m.entitlement !== 'verified' && m.state === 'OK') continue;
                    if (this.quotaMatrixOnlyBlocked && m.state === 'OK' && m.rpd_limit === null && !m.itpm_limit && !m.max_output_cap) continue;
                    rows.push({ channel_id: ch.id, channel_name: ch.name, ...m });
                }
            }
            return rows.slice(0, 250);
        },
        clearCache() {
            fetch('/api/system/clear-cache', { method: 'POST' })
                .then(r => r.json())
                .then(d => this.showToast(`${this.t('toast_cache_cleared')} (${d.entries_removed || 0})`));
        },
        rebuildRegistry() {
            fetch('/api/system/rebuild-registry', { method: 'POST' })
                .then(r => r.json())
                .then(d => {
                    this.fetchMetrics();
                    this.showToast(`${this.t('toast_reg_rebuilt')} (${d.models_count || 0})`);
                });
        },
        pruneLogs() {
            const days = this.settingsForm.log_retention_days || 30;
            fetch(`/api/system/prune-logs?days=${encodeURIComponent(days)}`, { method: 'POST' })
                .then(r => r.json())
                .then(d => {
                    this.fetchMetrics();
                    this.showToast(`${this.t('toast_logs_pruned')} (${d.deleted_rows || 0})`);
                });
        },
        testAllChannels(channels) {
            (channels || []).forEach(ch => this.testChannel(ch.id));
        },
        clearErrors() {
            fetch('/api/errors', { method: 'DELETE' })
                .then(() => {
                    this.fetchMetrics();
                    this.fetchErrors(1);
                    this.showToast(this.t('toast_errs_cleared'));
                });
        },
        exportTrafficCsv() {
            const rows = this.filteredLogs();
            const header = 'time,model,channel,client_key,prompt_tokens,completion_tokens,latency_sec,mode\n';
            const body = rows.map(l =>
                [l.time, l.model, l.channel, l.token_name || '', l.prompt_tokens, l.completion_tokens, l.latency_sec, l.is_stream ? 'Stream' : 'Standard']
                    .map(v => `"${String(v).replace(/"/g, '""')}"`).join(',')
            ).join('\n');
            const blob = new Blob([header + body], { type: 'text/csv;charset=utf-8;' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `mdd_traffic_${new Date().toISOString().slice(0, 10)}.csv`;
            a.click();
            URL.revokeObjectURL(url);
        },
        filteredChannels(channels) {
            let list = [...(channels || [])];
            if (this.channelsFilter === 'active') {
                list = list.filter(c => c.status === 'Active' || c.status === 1);
            } else if (this.channelsFilter === 'disabled') {
                list = list.filter(c => c.status !== 'Active' && c.status !== 1);
            }
            const dir = this.channelsSortDir === 'asc' ? 1 : -1;
            const col = this.channelsSortCol;
            list.sort((a, b) => {
                const va = Number(a[col] ?? 0);
                const vb = Number(b[col] ?? 0);
                return (va - vb) * dir;
            });
            return list;
        },
        parseContextNum(ctx) {
            if (!ctx || ctx === 'Audio' || ctx === 'Text' || ctx === '-') return 0;
            return parseInt(String(ctx).replace(/,/g, ''), 10) || 0;
        },
        formatContext(ctx) {
            const n = this.parseContextNum(ctx);
            if (!n) return ctx || '-';
            if (n >= 1000000) return `${(n / 1000000).toFixed(n % 1000000 === 0 ? 0 : 1)}M`;
            if (n >= 1000) return `${Math.round(n / 1000)}K`;
            return String(n);
        },
        formatDailyLimit(n) {
            const val = Number(n || 0);
            if (!val) return '-';
            const unit = this.lang === 'ar' ? 'يوم' : 'day';
            return `${this.formatNumber(val)} / ${unit}`;
        },
        formatMinuteLimit(lim) {
            if (!lim || lim === '-') return '-';
            if (this.lang === 'en') return lim;
            return lim
                .replace('ITPM', 'إدخال/د')
                .replace('TPM', 'توكن/د')
                .replace('RPM', 'طلب/د');
        },
        formatLatency(sec) {
            const s = Number(sec || 0);
            if (s < 1) return `${Math.round(s * 1000)} ms`;
            return `${s.toFixed(2)} s`;
        },
        formatSpeed(spd) {
            if (!spd || spd === '-') return '-';
            if (this.lang === 'ar') return spd;
            return spd
                .replace('بطيء نسبياً', 'Slow')
                .replace('خاطف', 'Ultra')
                .replace('فائق', 'Instant')
                .replace('سريع', 'Fast')
                .replace('متوسط', 'Medium')
                .replace('متوازن', 'Balanced')
                .replace('دقيق', 'Precise')
                .replace('فوري', 'Real-time');
        },
        formatLimits(lim) {
            if (!lim || lim === '-') return '-';
            if (this.lang === 'ar') return lim;
            return lim.replace('طوارئ', 'Fallback');
        },
        formatSkill(skill) {
            if (!skill) return '-';
            if (this.lang === 'ar') return skill;
            const map = {
                'تخطيط معماري': 'Architecture',
                'استنتاج معقد': 'Deep Reasoning',
                'مراجعة أمنية': 'Security Audit',
                'أدوات الوكلاء': 'Tool Calling',
                'كتابة كود': 'Code Gen',
                'تفكير سريع': 'Fast Reasoning',
                'أوزان مفتوحة': 'Open Weights',
                'تحليل صور': 'Vision',
                'سرعة فائقة': 'Ultra Speed',
                'تصنيف سريع': 'Classification',
                'بلاغة عربية': 'Arabic Prose',
                'مهام بسيطة': 'Lightweight',
                'صوت لنص': 'Speech-to-Text',
                'نطق سعودي': 'Arabic TTS'
            };
            return map[skill] || skill;
        },
        calcBarHeight(val) {
            const max = Math.max(...(this.data.telemetry?.hourly_chart?.map(b => b.requests) || [1]), 10);
            return Math.max(8, Math.round((val / max) * 110));
        },
        formatNumber(num) {
            if (num === undefined || num === null) return '0';
            return Number(num).toLocaleString('en-US');
        },
        calcPercent(part, total) {
            if (!total || total === 0) return 0;
            return Math.min(100, Math.max(0, ((part / total) * 100).toFixed(1)));
        }
    };
}
