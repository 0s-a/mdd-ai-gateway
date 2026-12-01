const I18N = {
    ar: {
        brand: "بوابة MDD AI",
        subtitle: "منصة التحكم",
        nav_overview: "لوحة القيادة",
        nav_channels: "القنوات",
        nav_models: "النماذج",
        nav_usage: "الاستخدام",
        nav_traffic: "السجل والمراقبة",
        nav_playground: "المختبر",
        copy_endpoint: "نسخ رابط API",
        copied: "تم النسخ",
        engine_status: "المحرك الخلفي :3030",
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
        // Channels
        ch_title: "مصفوفة المزودين والحسابات",
        ch_sub: "الرصيد المتبقي لليوم، سقف الدقيقة اللحظي (RPM)، وتفاصيل الحسابات لكل مزود",
        ch_accounts: "حسابات",
        ch_next_reset: "التجديد القادم",
        ch_daily_rem: "المتبقي لليوم (Daily)",
        ch_min_rem: "المتبقي في الدقيقة (RPM)",
        ch_groq_tpm: "توكنات الدقيقة (Live TPM)",
        ch_accounts_list: "الحسابات المربوطة:",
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
        det_loading_raw: "جاري تحميل البيانات الخام..."
    },
    en: {
        brand: "MDD AI Gateway",
        subtitle: "Control Plane",
        nav_overview: "Overview",
        nav_channels: "Channels",
        nav_models: "Models",
        nav_usage: "Usage",
        nav_traffic: "Logs & Traffic",
        nav_playground: "Playground",
        copy_endpoint: "Copy API Endpoint",
        copied: "Copied",
        engine_status: "Engine :3030",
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
        // Channels
        ch_title: "Providers & Channels Matrix",
        ch_sub: "Real-time daily remaining quota, minute RPM limits, and per-account breakdown",
        ch_accounts: "Accounts",
        ch_next_reset: "Next Reset",
        ch_daily_rem: "Daily Remaining",
        ch_min_rem: "Minute Remaining (RPM)",
        ch_groq_tpm: "Live Minute Tokens (TPM)",
        ch_accounts_list: "Connected Accounts:",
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
        det_loading_raw: "Loading raw metadata..."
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
        modelDetail: null,
        modelDetailTab: 'overview',
        modelRawJson: null,
        loadingRaw: false,
        providerDetail: null,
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
            if (this.currentView === 'usage') this.fetchUsage(this.usageDays);
            setInterval(() => this.fetchMetrics(), 3000);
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
            if (viewName === 'usage') {
                this.fetchUsage(this.usageDays);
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
                case 'usage': return this.t('nav_usage');
                case 'traffic': return this.t('nav_traffic');
                case 'playground': return this.t('nav_playground');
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
        filteredLogs() {
            let logs = [...(this.data.telemetry?.recent_logs || [])];
            if (this.trafficFilter === 'gemini') {
                logs = logs.filter(l => l.model.toLowerCase().includes('gemini') || l.model.toLowerCase().includes('gemma'));
            } else if (this.trafficFilter === 'groq') {
                logs = logs.filter(l => l.model.toLowerCase().includes('qwen') || l.model.toLowerCase().includes('allam') || l.model.toLowerCase().includes('oss') || l.model.toLowerCase().includes('whisper'));
            } else if (this.trafficFilter === 'openrouter') {
                logs = logs.filter(l => l.model.toLowerCase().includes('nvidia') || l.model.includes(':free') || l.model.toLowerCase().includes('liquid'));
            }
            if (this.trafficMode === 'stream') {
                logs = logs.filter(l => !!l.is_stream);
            } else if (this.trafficMode === 'standard') {
                logs = logs.filter(l => !l.is_stream);
            }
            if (this.trafficSearch && this.trafficSearch.trim()) {
                const q = this.trafficSearch.trim().toLowerCase();
                logs = logs.filter(l => l.model.toLowerCase().includes(q) || l.channel.toLowerCase().includes(q));
            }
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
        sortChannels(col) {
            if (this.channelsSortCol === col) {
                this.channelsSortDir = this.channelsSortDir === 'asc' ? 'desc' : 'asc';
            } else {
                this.channelsSortCol = col;
                this.channelsSortDir = col === 'id' ? 'asc' : 'desc';
            }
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
