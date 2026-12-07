function controlPlane(initialView = 'overview', initialTab = '') {
  return {
    currentView: initialView || 'overview',
    mobileMenuOpen: false,
    lang: localStorage.getItem('madad_lang') || 'ar',
    data: {},
    adaptiveData: null,
    quotaMatrix: null,
    loading: false,
    _lastStatusAt: 0,
    backendOnline: false,
    copiedEndpoint: false,
    copiedKey: '',
    _statusTimer: null,
    _tailTimer: null,
    _liveEventSource: null,
    isPageVisible: true,
    fmt: window.MDD_FMT,

    activity: {
      tab: 'requests',
      search: '',
      provider: 'all',
      date: '',
      mode: 'all',
      errorCode: 'all',
      errorSeverity: 'all',
      routingOutcome: 'all',
      sortCol: 'id',
      sortDir: 'desc',
      page: 1,
      limit: 30,
      liveTail: false,
      requestsData: { items: [], total: 0, page: 1, pages: 1, summary: {} },
      errorsData: { items: [], total: 0, page: 1, pages: 1, summary: {} },
      routingData: { items: [], total: 0, page: 1, pages: 1, summary: {} }
    },

    providersState: {
      tab: 'channels',
      selectedProvider: 'all',
      search: '',
      statusFilter: 'all',
      sortCol: 'id',
      sortDir: 'asc',
      matrixProvider: 'all',
      matrixChannel: 'all',
      matrixOnlyBlocked: false,
      channelDrawer: null,
      showChannelModal: false,
      channelForm: { id: null, name: '', type: 24, key: '', base_url: '', tier: 'free', account_group: '', owner_label: '', models: '', priority: 10 },
      channelTests: {}
    },

    modelsState: {
      search: '',
      provider: 'all',
      capability: 'all',
      sortCol: 'rank',
      sortDir: 'asc',
      drawerModel: null,
      drawerTab: 'specs',
      rawJson: null,
      loadingRaw: false,
      copiedCurl: false
    },

    analyticsState: {
      days: 7,
      date: '',
      chartMetric: 'requests',
      sortCol: 'requests',
      sortDir: 'desc',
      data: {}
    },

    playground: {
      model: 'mdd-auto',
      message: 'أهلاً بك! عرف عن نفسك في جملة واحدة.',
      testing: false,
      result: null
    },

    settingsState: {
      tab: 'keys',
      tokensList: [],
      showTokenForm: false,
      tokenForm: { name: '', allowed_models: '' },
      form: {},
      saved: false
    },

    traceDrawer: {
      open: false,
      loading: false,
      requestId: '',
      data: null,
      fallback: null,
      error: ''
    },

    confirmModal: {
      open: false,
      title: '',
      message: '',
      confirmLabel: '',
      danger: true,
      busy: false,
      _action: null
    },

    toast: {
      visible: false,
      message: '',
      type: 'ok',
      _timer: null
    },

    t(key) {
      return (window.MDD_I18N[this.lang] && window.MDD_I18N[this.lang][key]) || key;
    },

    toggleLang() {
      this.lang = this.lang === 'ar' ? 'en' : 'ar';
      localStorage.setItem('madad_lang', this.lang);
      this.applyLang();
    },

    applyLang() {
      const el = document.documentElement;
      if (el) {
        el.setAttribute('lang', this.lang);
        el.setAttribute('dir', this.lang === 'ar' ? 'rtl' : 'ltr');
      }
    },

    formatNumber(num) {
      return this.fmt.formatNumber(num);
    },

    calcPercent(part, total) {
      return this.fmt.calcPercent(part, total);
    },

    formatContext(ctx) {
      return this.fmt.formatContext(ctx);
    },

    formatLatency(sec) {
      return this.fmt.formatLatency(sec);
    },

    formatAgo(sec) {
      return this.fmt.formatAgo(sec);
    },

    todayDateStr() {
      return this.fmt.todayDateStr();
    },

    showToast(message, type = 'ok') {
      if (this.toast._timer) {
        clearTimeout(this.toast._timer);
      }
      this.toast.message = message;
      this.toast.type = type;
      this.toast.visible = true;
      this.toast._timer = setTimeout(() => {
        this.toast.visible = false;
      }, 3000);
    },

    _handleErr(err) {
      if (err && err.name === 'AbortError') return;
      this.showToast(err?.message || 'Request failed', 'error');
    },

    copyText(text, tag) {
      if (!navigator.clipboard?.writeText) return;
      navigator.clipboard.writeText(text).then(() => {
        if (tag) {
          this.copiedKey = tag;
          setTimeout(() => { if (this.copiedKey === tag) this.copiedKey = ''; }, 2000);
        } else {
          this.showToast(this.t('toast_copied'), 'ok');
        }
      }).catch(() => {});
    },

    copyEndpoint() {
      this.copyText(window.location.origin + '/v1');
      this.copiedEndpoint = true;
      setTimeout(() => { this.copiedEndpoint = false; }, 2000);
    },

    init() {
      const params = new URLSearchParams(window.location.search);
      const urlTab = params.get('tab');
      const urlDate = params.get('date');
      const urlProv = params.get('provider');

      if (this.currentView === 'activity') {
        if (urlTab) this.activity.tab = urlTab;
        if (urlDate) this.activity.date = urlDate;
        if (urlProv) this.activity.provider = urlProv;
      } else if (this.currentView === 'providers') {
        if (urlTab) this.providersState.tab = urlTab;
        if (urlProv) this.providersState.selectedProvider = urlProv;
      } else if (this.currentView === 'settings') {
        if (urlTab) this.settingsState.tab = urlTab;
      } else if (this.currentView === 'analytics') {
        if (urlDate) this.analyticsState.date = urlDate;
      }
      if (urlProv && this.currentView === 'models') {
        this.modelsState.provider = urlProv;
      }

      if (initialTab) {
        if (this.currentView === 'activity') this.activity.tab = initialTab;
        else if (this.currentView === 'providers') this.providersState.tab = initialTab;
        else if (this.currentView === 'settings') this.settingsState.tab = initialTab;
      }

      this.applyLang();

      document.addEventListener('visibilitychange', () => {
        this.isPageVisible = document.visibilityState === 'visible';
      });

      window.addEventListener('popstate', (e) => {
        const path = window.location.pathname.replace(/^\/+/, '');
        let view = path === '' ? 'overview' : path;
        if (view === 'channels') view = 'providers';
        if (view === 'traffic') view = 'activity';
        if (view === 'usage') view = 'analytics';
        if (view === 'tokens') view = 'settings';

        const p2 = new URLSearchParams(window.location.search);
        this.switchView(view, {
          skipHistory: true,
          tab: p2.get('tab'),
          provider: p2.get('provider'),
          date: p2.get('date')
        });
      });

      this.fetchMetrics({ force: true }).then(() => {
        this.loadViewData(this.currentView, { skipStatus: true });
      }).catch(() => {
        this.loadViewData(this.currentView, { skipStatus: true });
      });

      this._statusTimer = setInterval(() => {
        if (!this.isPageVisible) return;
        if (['overview', 'providers', 'routing'].includes(this.currentView)) {
          this.fetchMetrics();
        }
        if (this.currentView === 'routing') {
          this.fetchAdaptive();
        }
        if (this.currentView === 'providers' && (this.providersState.tab === 'matrix' || this.providersState.channelDrawer)) {
          this.fetchQuotaMatrix();
        }
      }, 8000);

      this._tailTimer = setInterval(() => {
        if (this.isPageVisible && this.currentView === 'activity' && this.activity.liveTail && !this._liveEventSource) {
          this.refreshActivity(this.activity.page || 1);
        }
      }, 5000);
    },

    toggleLiveTail() {
      this.activity.liveTail = !this.activity.liveTail;
      if (this.activity.liveTail) {
        this._startLiveStream();
      } else {
        this._stopLiveStream();
      }
    },

    _startLiveStream() {
      this._stopLiveStream();
      if (typeof EventSource === 'undefined') return;
      try {
        const es = new EventSource('/api/logs/stream');
        es.addEventListener('update', () => {
          if (this.isPageVisible && this.currentView === 'activity' && this.activity.liveTail) {
            this.refreshActivity(this.activity.page || 1, { syncCounts: true });
          }
        });
        es.onerror = () => {
          // Allow automatic browser reconnect; fallback timer handles offline periods cleanly
        };
        this._liveEventSource = es;
      } catch (_e) {
        this._liveEventSource = null;
      }
    },

    _stopLiveStream() {
      if (this._liveEventSource) {
        try {
          this._liveEventSource.close();
        } catch (_e) {}
        this._liveEventSource = null;
      }
    },

    switchView(viewName, opts = {}) {
      this.mobileMenuOpen = false;
      this.currentView = viewName;
      if (viewName !== 'activity' && this._liveEventSource) {
        this.activity.liveTail = false;
        this._stopLiveStream();
      }

      if (opts.tab) {
        if (viewName === 'activity') this.activity.tab = opts.tab;
        if (viewName === 'providers') this.providersState.tab = opts.tab;
        if (viewName === 'settings') this.settingsState.tab = opts.tab;
      }
      if (opts.provider) {
        if (viewName === 'activity') this.activity.provider = opts.provider;
        if (viewName === 'providers') this.providersState.selectedProvider = opts.provider;
        if (viewName === 'models') this.modelsState.provider = opts.provider;
      }
      if (opts.date) {
        if (viewName === 'activity') this.activity.date = opts.date;
        if (viewName === 'analytics') this.analyticsState.date = opts.date;
      }

      if (!opts.skipHistory) {
        const base = viewName === 'overview' ? '/' : ('/' + viewName);
        const qp = new URLSearchParams();
        let activeTab = '';
        if (viewName === 'activity') activeTab = this.activity.tab;
        else if (viewName === 'providers') activeTab = this.providersState.tab;
        else if (viewName === 'settings') activeTab = this.settingsState.tab;

        if (activeTab && activeTab !== (viewName === 'activity' ? 'requests' : viewName === 'providers' ? 'channels' : 'keys')) {
          qp.set('tab', activeTab);
        }
        let prov = '';
        if (viewName === 'activity') prov = this.activity.provider;
        else if (viewName === 'providers') prov = this.providersState.selectedProvider;
        else if (viewName === 'models') prov = this.modelsState.provider;
        if (prov && prov !== 'all') qp.set('provider', prov);

        let dt = '';
        if (viewName === 'activity') dt = this.activity.date;
        else if (viewName === 'analytics') dt = this.analyticsState.date;
        if (dt) qp.set('date', dt);

        const qsStr = qp.toString();
        const targetUrl = base + (qsStr ? ('?' + qsStr) : '');
        if (window.location.pathname + window.location.search !== targetUrl) {
          window.history.pushState({ view: viewName }, '', targetUrl);
        }
      }

      this.loadViewData(viewName);
    },

    getViewTitle() {
      const titles = {
        overview: this.t('nav_overview'),
        activity: this.t('nav_activity'),
        providers: this.t('nav_providers'),
        models: this.t('nav_models'),
        routing: this.t('nav_routing'),
        analytics: this.t('nav_analytics'),
        playground: this.t('nav_playground'),
        settings: this.t('nav_settings')
      };
      return titles[this.currentView] || this.t('nav_overview');
    },

    loadViewData(viewName, opts = {}) {
      if (viewName === 'overview') {
        if (!opts.skipStatus) this.fetchMetrics();
      } else if (viewName === 'activity') {
        this.refreshActivity(this.activity.page || 1, { syncCounts: true });
      } else if (viewName === 'providers') {
        const tasks = [this.fetchQuotaMatrix()];
        if (!opts.skipStatus) tasks.unshift(this.fetchMetrics());
        Promise.all(tasks).catch(() => {});
      } else if (viewName === 'models') {
        if (!opts.skipStatus) this.fetchMetrics();
      } else if (viewName === 'routing') {
        const tasks = [this.fetchAdaptive()];
        if (!opts.skipStatus) tasks.unshift(this.fetchMetrics());
        Promise.all(tasks).catch(() => {});
      } else if (viewName === 'analytics') {
        if (this.analyticsState.date) {
          this.fetchUsageByDate(this.analyticsState.date);
        } else {
          this.fetchUsage(this.analyticsState.days || 7);
        }
      } else if (viewName === 'playground') {
        if (!this.data.telemetry && !opts.skipStatus) this.fetchMetrics();
      } else if (viewName === 'settings') {
        Promise.all([this.fetchTokens(), this.fetchSettings()]).catch(() => {});
      }
    },

    async fetchMetrics({ force = false } = {}) {
      if (!force && this.data?.telemetry && (Date.now() - this._lastStatusAt) < 2500) {
        return;
      }
      this.loading = true;
      try {
        const res = await window.MDD_API.status();
        this.data = res || {};
        this._lastStatusAt = Date.now();
        this.backendOnline = this.data?.backend?.status === 'online';
      } catch (err) {
        this._handleErr(err);
      } finally {
        this.loading = false;
      }
    },

    async fetchAdaptive() {
      try {
        const res = await window.MDD_API.adaptive();
        this.adaptiveData = res || null;
      } catch (err) {
        this._handleErr(err);
      }
    },

    async fetchQuotaMatrix() {
      try {
        const res = await window.MDD_API.quotaMatrix();
        this.quotaMatrix = res || null;
        if (this.providersState.channelDrawer) {
          const chId = this.providersState.channelDrawer.id;
          const found = (this.quotaMatrix?.channels || []).find(c => c.id === chId);
          if (found) {
            this.providersState.channelDrawer = { ...this.providersState.channelDrawer, quota_matrix: found };
          }
        }
      } catch (err) {
        this._handleErr(err);
      }
    },

    hasAlertBanner() {
      const counts = this.alertCounts();
      return counts.openCircuits > 0 || counts.isolatedChannels > 0;
    },

    alertCounts() {
      const openCircuits = Number(this.data?.smart_router?.open_circuits || 0);
      let isolatedChannels = 0;
      const provs = Object.values(this.data?.providers || {});
      for (const p of provs) {
        for (const ch of (p.channels || [])) {
          if (ch.status === 'Active' && ((ch.runtime_state && ch.runtime_state !== 'OK') || (ch.blocked_models || 0) > 0)) {
            isolatedChannels++;
          }
        }
      }
      return { openCircuits, isolatedChannels };
    },

    calcBarHeight(val) {
      const chart = this.data?.telemetry?.hourly_chart || [];
      const num = Number(val || 0);
      if (!chart.length || !num) return 6;
      const max = Math.max(...chart.map(c => Number(c.requests ?? c.reqs ?? 0)), 1);
      return Math.max(8, Math.min(112, Math.round((num / max) * 112)));
    },

    setActivityTab(tab) {
      this.activity.tab = tab;
      const qp = new URLSearchParams(window.location.search);
      if (tab === 'requests') qp.delete('tab');
      else qp.set('tab', tab);
      const qsStr = qp.toString();
      window.history.replaceState({}, '', window.location.pathname + (qsStr ? ('?' + qsStr) : ''));
      this.refreshActivity(1);
    },

    async refreshActivity(page = 1, opts = {}) {
      this.activity.page = page;
      const { tab, limit, provider, mode, date, errorCode, errorSeverity, routingOutcome, sortCol, sortDir, search } = this.activity;
      const shared = {
        provider: provider === 'all' ? undefined : provider,
        date: date || undefined,
        q: search || undefined
      };
      const jobs = [];
      const syncCounts = Boolean(opts.syncCounts || page === 1);

      if (tab === 'requests') {
        jobs.push(
          window.MDD_API.logs({
            page,
            limit,
            ...shared,
            mode: mode === 'all' ? undefined : mode,
            sort: sortCol,
            dir: sortDir
          }).then(res => {
            this.activity.requestsData = res || { items: [], total: 0, page: 1, pages: 1, summary: {} };
          })
        );
      } else if (syncCounts) {
        jobs.push(
          window.MDD_API.logs({ page: 1, limit: 1, ...shared, mode: mode === 'all' ? undefined : mode }).then(res => {
            if (res) this.activity.requestsData = { ...this.activity.requestsData, total: res.total || 0 };
          }).catch(() => {})
        );
      }

      if (tab === 'errors') {
        jobs.push(
          window.MDD_API.errors({
            page,
            limit,
            ...shared,
            code: errorCode === 'all' ? undefined : errorCode,
            severity: errorSeverity === 'all' ? undefined : errorSeverity
          }).then(res => {
            this.activity.errorsData = res || { items: [], total: 0, page: 1, pages: 1, summary: {} };
          })
        );
      } else if (syncCounts) {
        jobs.push(
          window.MDD_API.errors({
            page: 1,
            limit: 1,
            ...shared,
            code: errorCode === 'all' ? undefined : errorCode,
            severity: errorSeverity === 'all' ? undefined : errorSeverity
          }).then(res => {
            if (res) this.activity.errorsData = { ...this.activity.errorsData, total: res.total || 0 };
          }).catch(() => {})
        );
      }

      if (tab === 'routing') {
        jobs.push(
          window.MDD_API.routingLogs({
            page,
            limit,
            ...shared,
            outcome: routingOutcome === 'all' ? undefined : routingOutcome
          }).then(res => {
            this.activity.routingData = res || { items: [], total: 0, page: 1, pages: 1, summary: {} };
          })
        );
      } else if (syncCounts) {
        jobs.push(
          window.MDD_API.routingLogs({ page: 1, limit: 1, ...shared, outcome: routingOutcome === 'all' ? undefined : routingOutcome }).then(res => {
            if (res) this.activity.routingData = { ...this.activity.routingData, total: res.total || 0 };
          }).catch(() => {})
        );
      }

      try {
        await Promise.all(jobs);
      } catch (err) {
        this._handleErr(err);
      }
    },

    formatAccountsLabel(count) {
      const n = Number(count || 0);
      if (this.lang === 'ar') {
        if (n === 1) return 'حساب واحد';
        if (n === 2) return 'حسابان';
        if (n >= 3 && n <= 10) return `${n} حسابات`;
        return `${n} حساب`;
      }
      return n === 1 ? '1 Account' : `${n} Accounts`;
    },

    formatCircuitsAlert(count) {
      const n = Number(count || 0);
      if (this.lang === 'ar') {
        if (n === 1) return 'قاطع دائرة واحد مفتوح';
        if (n === 2) return 'قاطعا دائرة مفتوحان';
        if (n >= 3 && n <= 10) return `${n} قواطع دائرة مفتوحة`;
        return `${n} قاطع دائرة مفتوح`;
      }
      return n === 1 ? '1 open circuit breaker' : `${n} open circuit breakers`;
    },

    formatIsolatedAlert(count) {
      const n = Number(count || 0);
      if (this.lang === 'ar') {
        if (n === 1) return 'قناة أو نموذج واحد معزول حالياً';
        if (n === 2) return 'قناتان أو نموذجان معزولان حالياً';
        if (n >= 3 && n <= 10) return `${n} قنوات أو نماذج معزولة حالياً`;
        return `${n} قناة أو نموذج معزول حالياً`;
      }
      return n === 1 ? '1 channel or model currently isolated' : `${n} channels or models currently isolated`;
    },

    sortActivity(col) {
      if (this.activity.sortCol === col) {
        this.activity.sortDir = this.activity.sortDir === 'asc' ? 'desc' : 'asc';
      } else {
        this.activity.sortCol = col;
        this.activity.sortDir = 'desc';
      }
      this.refreshActivity(1);
    },

    exportActivityCsv() {
      const { tab, requestsData, routingData } = this.activity;
      const items = tab === 'requests' ? (requestsData.items || []) : tab === 'routing' ? (routingData.items || []) : [];
      if (!items.length) {
        this.showToast(this.t('no_data'), 'error');
        return;
      }
      if (tab === 'requests') {
        const headers = [this.t('act_col_time'), 'request_id', this.t('act_col_model'), this.t('act_col_channel'), this.t('act_col_client'), this.t('in_tokens'), this.t('out_tokens'), this.t('latency'), this.t('act_col_mode'), this.t('status')];
        const rows = items.map(r => [r.time, r.request_id || '', r.model, r.channel, r.token_name || '', r.prompt_tokens, r.completion_tokens, r.latency_sec, r.cache_hit ? 'Cache' : (r.is_stream ? 'Stream' : 'Standard'), r.status_code || 200]);
        this.fmt.downloadCsv(`mdd_requests_${this.todayDateStr()}.csv`, headers, rows);
      } else {
        const headers = [this.t('act_col_time'), 'request_id', this.t('act_col_requested'), this.t('act_col_resolved'), 'final_model', this.t('act_col_reason'), this.t('act_col_dec_ms'), this.t('act_col_outcome')];
        const rows = items.map(r => [r.time, r.request_id || '', r.requested, r.resolved, r.final_model || r.resolved, r.reason, r.decision_ms, r.outcome]);
        this.fmt.downloadCsv(`mdd_routing_${this.todayDateStr()}.csv`, headers, rows);
      }
    },

    confirmClearErrors() {
      this.confirmModal = {
        open: true,
        title: this.t('act_clear_errs'),
        message: this.t('confirm_clear_errors'),
        confirmLabel: this.t('delete'),
        danger: true,
        busy: false,
        _action: async () => {
          this.confirmModal.busy = true;
          try {
            await window.MDD_API.clearErrors();
            this.showToast(this.t('toast_errs_cleared'), 'ok');
            await Promise.all([this.refreshActivity(1), this.fetchMetrics()]);
            this.confirmModal.open = false;
          } catch (err) {
            this._handleErr(err);
          } finally {
            this.confirmModal.busy = false;
          }
        }
      };
    },

    providerEntries() {
      const provs = this.data?.providers || {};
      return Object.entries(provs).map(([name, info]) => ({ name, ...info }));
    },

    visibleChannels() {
      const { selectedProvider, search, statusFilter, sortCol, sortDir } = this.providersState;
      let all = [];
      const provs = this.data?.providers || {};
      Object.entries(provs).forEach(([pName, pInfo]) => {
        const chs = pInfo.channels || [];
        chs.forEach(ch => {
          all.push({ ...ch, provider: pName });
        });
      });

      if (selectedProvider !== 'all') {
        all = all.filter(c => c.provider === selectedProvider);
      }

      if (search) {
        const q = search.toLowerCase();
        all = all.filter(c => 
          (c.name && c.name.toLowerCase().includes(q)) ||
          (c.owner_label && c.owner_label.toLowerCase().includes(q)) ||
          String(c.id).includes(q)
        );
      }

      if (statusFilter !== 'all') {
        all = all.filter(c => {
          if (statusFilter === 'active') return c.status === 'Active';
          if (statusFilter === 'isolated') return c.status === 'Active' && (c.runtime_state !== 'OK' || (c.blocked_models || 0) > 0);
          if (statusFilter === 'disabled') return c.status !== 'Active';
          return true;
        });
      }

      all.sort((a, b) => {
        let va = a[sortCol];
        let vb = b[sortCol];
        if (va === undefined || va === null) va = '';
        if (vb === undefined || vb === null) vb = '';
        if (typeof va === 'string') {
          return sortDir === 'asc' ? va.localeCompare(vb) : vb.localeCompare(va);
        }
        return sortDir === 'asc' ? (va - vb) : (vb - va);
      });

      return all;
    },

    sortChannels(col) {
      if (this.providersState.sortCol === col) {
        this.providersState.sortDir = this.providersState.sortDir === 'asc' ? 'desc' : 'asc';
      } else {
        this.providersState.sortCol = col;
        this.providersState.sortDir = 'asc';
      }
    },

    setProvidersTab(tab) {
      this.providersState.tab = tab;
      const qp = new URLSearchParams(window.location.search);
      if (tab === 'channels') qp.delete('tab');
      else qp.set('tab', tab);
      const qsStr = qp.toString();
      window.history.replaceState({}, '', window.location.pathname + (qsStr ? ('?' + qsStr) : ''));
      if (tab === 'matrix' && !this.quotaMatrix) {
        this.fetchQuotaMatrix();
      }
    },

    selectProviderFilter(name) {
      this.providersState.selectedProvider = name;
    },

    async openChannelDrawer(ch) {
      this.providersState.channelDrawer = ch;
      if (!this.quotaMatrix) {
        await this.fetchQuotaMatrix();
      } else {
        const found = (this.quotaMatrix?.channels || []).find(c => c.id === ch.id);
        if (found) {
          this.providersState.channelDrawer = { ...ch, quota_matrix: found };
        }
      }
    },

    channelInspectorModels() {
      const drawer = this.providersState.channelDrawer;
      if (!drawer) return [];
      const qmCh = drawer.quota_matrix || (this.quotaMatrix?.channels || []).find(c => c.id === drawer.id);
      const models = qmCh?.models || [];
      const filtered = models.filter(m => m.entitlement === 'verified' || m.state !== 'OK');
      filtered.sort((a, b) => {
        if (a.state !== 'OK' && b.state === 'OK') return -1;
        if (a.state === 'OK' && b.state !== 'OK') return 1;
        return (a.model_id || '').localeCompare(b.model_id || '');
      });
      return filtered;
    },

    filteredQuotaMatrixRows() {
      const { matrixProvider, matrixChannel, matrixOnlyBlocked } = this.providersState;
      const channels = this.quotaMatrix?.channels || [];
      const out = [];

      for (const ch of channels) {
        if (matrixProvider !== 'all' && ch.provider_name !== matrixProvider) continue;
        if (matrixChannel !== 'all' && String(ch.id) !== String(matrixChannel)) continue;
        for (const m of (ch.models || [])) {
          if (m.entitlement !== 'verified' && m.state === 'OK') continue;
          if (matrixOnlyBlocked && m.state === 'OK') continue;
          out.push({
            channel_id: ch.id,
            channel_name: ch.name,
            provider_name: ch.provider_name,
            channel_status: ch.status,
            ...m
          });
        }
      }
      out.sort((a, b) => {
        if (a.state !== 'OK' && b.state === 'OK') return -1;
        if (a.state === 'OK' && b.state !== 'OK') return 1;
        return (a.channel_id - b.channel_id) || (a.model_id || '').localeCompare(b.model_id || '');
      });
      return out.slice(0, 300);
    },

    openChannelModal(ch = null) {
      if (ch) {
        this.providersState.channelForm = {
          id: ch.id,
          name: ch.name || '',
          type: ch.type || 24,
          key: '',
          base_url: ch.base_url || '',
          tier: ch.tier || 'free',
          account_group: ch.account_group || '',
          owner_label: ch.owner_label || '',
          models: Array.isArray(ch.models) ? ch.models.join(', ') : (ch.models || ''),
          priority: ch.priority !== undefined ? ch.priority : 10
        };
      } else {
        this.providersState.channelForm = {
          id: null,
          name: '',
          type: 24,
          key: '',
          base_url: '',
          tier: 'free',
          account_group: '',
          owner_label: '',
          models: '',
          priority: 10
        };
      }
      this.providersState.showChannelModal = true;
    },

    async saveChannel() {
      const form = this.providersState.channelForm;
      if (!form.name || !form.name.trim()) {
        this.showToast(this.t('err_name_required'), 'error');
        return;
      }
      if (!form.id && Number(form.type) !== 99 && (!form.key || !form.key.trim())) {
        this.showToast(this.t('err_key_required'), 'error');
        return;
      }

      const payload = {
        name: form.name.trim(),
        type: Number(form.type),
        base_url: form.base_url ? form.base_url.trim() : '',
        tier: form.tier || 'free',
        account_group: form.account_group ? form.account_group.trim() : '',
        owner_label: form.owner_label ? form.owner_label.trim() : '',
        models: Array.isArray(form.models) ? form.models.join(',') : (form.models ? form.models.trim() : ''),
        priority: Number(form.priority || 10)
      };
      if (form.key && form.key.trim()) {
        payload.key = form.key.trim();
      }

      try {
        if (form.id) {
          await window.MDD_API.updateChannel(form.id, payload);
          this.showToast(this.t('toast_ch_updated'), 'ok');
        } else {
          await window.MDD_API.createChannel(payload);
          this.showToast(this.t('toast_ch_created'), 'ok');
        }
        this.providersState.showChannelModal = false;
        await Promise.all([this.fetchMetrics(), this.fetchQuotaMatrix()]);
      } catch (err) {
        this._handleErr(err);
      }
    },

    async toggleChannelStatus(channelId) {
      try {
        await window.MDD_API.toggleChannel(channelId);
        this.showToast(this.t('toast_ch_toggled'), 'ok');
        await Promise.all([this.fetchMetrics(), this.fetchQuotaMatrix()]);
      } catch (err) {
        this._handleErr(err);
      }
    },

    confirmDeleteChannel(ch) {
      this.confirmModal = {
        open: true,
        title: this.t('delete') + ': ' + ch.name,
        message: this.t('confirm_del_channel'),
        confirmLabel: this.t('delete'),
        danger: true,
        busy: false,
        _action: async () => {
          this.confirmModal.busy = true;
          try {
            await window.MDD_API.deleteChannel(ch.id);
            this.showToast(this.t('toast_ch_deleted'), 'ok');
            if (this.providersState.channelDrawer?.id === ch.id) {
              this.providersState.channelDrawer = null;
            }
            this.confirmModal.open = false;
            await Promise.all([this.fetchMetrics(), this.fetchQuotaMatrix()]);
          } catch (err) {
            this._handleErr(err);
          } finally {
            this.confirmModal.busy = false;
          }
        }
      };
    },

    async testChannel(channelId) {
      this.providersState.channelTests = {
        ...this.providersState.channelTests,
        [channelId]: { testing: true, result: null }
      };
      try {
        const res = await window.MDD_API.testChannel(channelId);
        this.providersState.channelTests = {
          ...this.providersState.channelTests,
          [channelId]: { testing: false, result: res }
        };
      } catch (err) {
        this.providersState.channelTests = {
          ...this.providersState.channelTests,
          [channelId]: { testing: false, result: { success: false, error: err.message } }
        };
      }
    },

    testVisibleChannels() {
      const chs = this.visibleChannels();
      chs.forEach(c => this.testChannel(c.id));
    },

    async syncQuotasNow() {
      try {
        await window.MDD_API.syncQuotas();
        await Promise.all([this.fetchMetrics(), this.fetchQuotaMatrix()]);
        this.showToast(this.t('toast_quotas_synced'), 'ok');
      } catch (err) {
        this._handleErr(err);
      }
    },

    async resetQuotaStates(channelId = null, modelId = null, includeDaily = false) {
      try {
        await window.MDD_API.resetQuotaStates({ channel_id: channelId, model_id: modelId, include_daily: includeDaily });
        await Promise.all([this.fetchMetrics(), this.fetchQuotaMatrix()]);
        this.showToast(this.t('toast_cooldowns_reset'), 'ok');
      } catch (err) {
        this._handleErr(err);
      }
    },

    filteredModels() {
      const { search, provider, capability, sortCol, sortDir } = this.modelsState;
      let list = [...(this.data?.telemetry?.models_catalog || [])];

      if (provider !== 'all') {
        list = list.filter(m => (m.provider || '').toLowerCase() === provider.toLowerCase());
      }

      if (capability !== 'all') {
        list = list.filter(m => {
          const ep = (m.endpoint_kind || 'chat').toLowerCase();
          if (capability === 'chat') return ep === 'chat';
          if (capability === 'audio') return ep.startsWith('audio') || m.tier === 'Audio';
          const caps = m.capabilities || {};
          if (Array.isArray(caps)) {
            return caps.map(c => String(c).toLowerCase()).includes(capability.toLowerCase());
          }
          return Boolean(caps[capability]);
        });
      }

      if (search && search.trim()) {
        const q = search.trim().toLowerCase();
        list = list.filter(m =>
          (m.id && m.id.toLowerCase().includes(q)) ||
          (m.provider && m.provider.toLowerCase().includes(q)) ||
          (m.family && m.family.toLowerCase().includes(q)) ||
          (m.description && m.description.toLowerCase().includes(q))
        );
      }

      const tierOrder = { S: 1, A: 2, B: 3, C: 4, Audio: 5 };
      list.sort((a, b) => {
        if (sortCol === 'tier') {
          const ta = tierOrder[a.tier] || 9;
          const tb = tierOrder[b.tier] || 9;
          return sortDir === 'asc' ? (ta - tb) : (tb - ta);
        }
        let va = a[sortCol];
        let vb = b[sortCol];
        if (sortCol === 'context_window') {
          va = this.fmt.parseContextNum(a.context_window ?? a.context);
          vb = this.fmt.parseContextNum(b.context_window ?? b.context);
        }
        if (va === undefined || va === null) return 1;
        if (vb === undefined || vb === null) return -1;
        if (typeof va === 'string') {
          return sortDir === 'asc' ? va.localeCompare(vb) : vb.localeCompare(va);
        }
        return sortDir === 'asc' ? (va - vb) : (vb - va);
      });

      return list;
    },

    sortModels(col) {
      if (this.modelsState.sortCol === col) {
        this.modelsState.sortDir = this.modelsState.sortDir === 'asc' ? 'desc' : 'asc';
      } else {
        this.modelsState.sortCol = col;
        this.modelsState.sortDir = 'asc';
      }
    },

    async openModelDrawer(modelId) {
      this.modelsState.drawerTab = 'specs';
      this.modelsState.rawJson = null;
      this.modelsState.drawerModel = { id: modelId };
      try {
        const res = await window.MDD_API.modelDetail(modelId);
        this.modelsState.drawerModel = res || { id: modelId };
      } catch (err) {
        this._handleErr(err);
      }
    },

    async switchModelDrawerTab(tab) {
      this.modelsState.drawerTab = tab;
      if (tab === 'json' && !this.modelsState.rawJson && this.modelsState.drawerModel?.id) {
        this.modelsState.loadingRaw = true;
        try {
          const res = await window.MDD_API.modelRaw(this.modelsState.drawerModel.id);
          this.modelsState.rawJson = res;
        } catch (err) {
          this._handleErr(err);
        } finally {
          this.modelsState.loadingRaw = false;
        }
      }
    },

    copyModelCurl(modelId) {
      const curl = this.fmt.buildCurlSnippet(window.location.origin, modelId);
      this.copyText(curl);
      this.modelsState.copiedCurl = true;
      setTimeout(() => { this.modelsState.copiedCurl = false; }, 2000);
    },

    testModelInPlayground(modelId) {
      this.modelsState.drawerModel = null;
      this.playground.model = modelId;
      this.playground.result = null;
      this.switchView('playground');
    },

    routingModelHealthRows() {
      const healths = this.data?.smart_router?.model_health || [];
      const aimdMap = this.adaptiveData?.adaptive?.aimd_channel_models || {};
      return healths.map(mh => {
        const suffix = ':' + mh.model;
        let aimd_slots = 0;
        let aimd_sum_limit = 0;
        let aimd_inflight = 0;
        let matchedCount = 0;

        Object.entries(aimdMap).forEach(([cmKey, val]) => {
          if (cmKey.endsWith(suffix)) {
            aimd_slots += 1;
            aimd_sum_limit += Number(val.concurrency_limit ?? 0);
            aimd_inflight += Number(val.in_flight ?? 0);
            matchedCount++;
          }
        });

        return {
          ...mh,
          aimd_slots,
          aimd_avg_limit: matchedCount ? Number((aimd_sum_limit / matchedCount).toFixed(1)) : null,
          aimd_inflight
        };
      });
    },

    async resetCircuits() {
      try {
        await window.MDD_API.resetCircuits();
        await Promise.all([this.fetchMetrics(), this.fetchQuotaMatrix(), this.fetchAdaptive()]);
        this.showToast(this.t('toast_cb_reset'), 'ok');
      } catch (err) {
        this._handleErr(err);
      }
    },

    async fetchUsage(days = 7) {
      this.analyticsState.days = days;
      this.analyticsState.date = '';
      try {
        const res = await window.MDD_API.usage({ days });
        this.analyticsState.data = res || {};
      } catch (err) {
        this._handleErr(err);
      }
    },

    async fetchUsageByDate(dateStr) {
      this.analyticsState.date = dateStr;
      try {
        const res = await window.MDD_API.usage({ date: dateStr });
        this.analyticsState.data = res || {};
      } catch (err) {
        this._handleErr(err);
      }
    },

    stepUsageDay(delta) {
      const current = this.analyticsState.date || this.todayDateStr();
      const nextDate = this.fmt.stepDateStr(current, delta);
      this.fetchUsageByDate(nextDate);
    },

    calcAnalyticsBarHeight(pt) {
      const chart = this.analyticsState.data?.timeline || [];
      if (!chart.length || !pt) return 6;
      const metric = this.analyticsState.chartMetric === 'tokens' ? 'tokens' : 'requests';
      const max = Math.max(...chart.map(c => Number(c[metric] || 0)), 1);
      const val = Number(pt[metric] || 0);
      if (!val) return 6;
      return Math.max(8, Math.min(112, Math.round((val / max) * 112)));
    },

    sortAnalyticsModels(col) {
      if (this.analyticsState.sortCol === col) {
        this.analyticsState.sortDir = this.analyticsState.sortDir === 'asc' ? 'desc' : 'asc';
      } else {
        this.analyticsState.sortCol = col;
        this.analyticsState.sortDir = 'desc';
      }
    },

    sortedAnalyticsModels() {
      const models = this.analyticsState.data?.by_model || [];
      const { sortCol, sortDir } = this.analyticsState;
      const list = [...models];
      list.sort((a, b) => {
        let va = a[sortCol];
        let vb = b[sortCol];
        if (va === undefined || va === null) va = 0;
        if (vb === undefined || vb === null) vb = 0;
        if (typeof va === 'string') {
          return sortDir === 'asc' ? va.localeCompare(vb) : vb.localeCompare(va);
        }
        return sortDir === 'asc' ? (va - vb) : (vb - va);
      });
      return list;
    },

    goToActivityDate(dateStr) {
      this.activity.date = dateStr;
      this.activity.tab = 'requests';
      this.switchView('activity', { tab: 'requests', date: dateStr });
    },

    exportAnalyticsCsv() {
      const models = this.sortedAnalyticsModels();
      if (!models.length) {
        this.showToast(this.t('no_data'), 'error');
        return;
      }
      const headers = [this.t('mod_col_model'), this.t('mod_col_prov'), this.t('an_total_reqs'), this.t('in_tokens'), this.t('out_tokens'), this.t('latency'), this.t('an_col_saved')];
      const rows = models.map(r => [r.model, r.provider, r.requests, r.prompt_tokens, r.completion_tokens, r.avg_latency_sec, r.saved_usd]);
      this.fmt.downloadCsv(`mdd_analytics_${this.analyticsState.date || (this.analyticsState.days + 'd')}.csv`, headers, rows);
    },

    async runPlaygroundTest() {
      const { model, message } = this.playground;
      if (!message || !message.trim()) return;
      this.playground.testing = true;
      this.playground.result = null;
      try {
        const res = await window.MDD_API.playground({ model, message });
        this.playground.result = res;
        await this.fetchMetrics();
      } catch (err) {
        this.playground.result = { success: false, error: err.message };
      } finally {
        this.playground.testing = false;
      }
    },

    setSettingsTab(tab) {
      this.settingsState.tab = tab;
      const qp = new URLSearchParams(window.location.search);
      if (tab === 'keys') qp.delete('tab');
      else qp.set('tab', tab);
      const qsStr = qp.toString();
      window.history.replaceState({}, '', window.location.pathname + (qsStr ? ('?' + qsStr) : ''));
    },

    async fetchTokens() {
      try {
        const res = await window.MDD_API.tokens();
        this.settingsState.tokensList = res?.tokens || res || [];
      } catch (err) {
        this._handleErr(err);
      }
    },

    openNewTokenModal() {
      this.settingsState.tokenForm = { name: '', allowed_models: '' };
      this.settingsState.showTokenForm = true;
    },

    async createToken() {
      const form = this.settingsState.tokenForm;
      if (!form.name || !form.name.trim()) {
        this.showToast(this.t('err_name_required'), 'error');
        return;
      }
      const payload = {
        name: form.name.trim(),
        allowed_models: Array.isArray(form.allowed_models)
          ? form.allowed_models.join(',')
          : (form.allowed_models ? form.allowed_models.trim() : '')
      };
      try {
        await window.MDD_API.createToken(payload);
        this.showToast(this.t('toast_tok_created'), 'ok');
        this.settingsState.showTokenForm = false;
        await this.fetchTokens();
      } catch (err) {
        this._handleErr(err);
      }
    },

    async toggleToken(id) {
      try {
        await window.MDD_API.toggleToken(id);
        this.showToast(this.t('toast_tok_toggled'), 'ok');
        await this.fetchTokens();
      } catch (err) {
        this._handleErr(err);
      }
    },

    confirmDeleteToken(tk) {
      this.confirmModal = {
        open: true,
        title: this.t('delete') + ': ' + tk.name,
        message: this.t('confirm_del_token'),
        confirmLabel: this.t('delete'),
        danger: true,
        busy: false,
        _action: async () => {
          this.confirmModal.busy = true;
          try {
            await window.MDD_API.deleteToken(tk.id);
            this.showToast(this.t('toast_tok_deleted'), 'ok');
            this.confirmModal.open = false;
            await this.fetchTokens();
          } catch (err) {
            this._handleErr(err);
          } finally {
            this.confirmModal.busy = false;
          }
        }
      };
    },

    async fetchSettings() {
      try {
        const res = await window.MDD_API.settings();
        this.settingsState.form = res?.settings || res || {};
      } catch (err) {
        this._handleErr(err);
      }
    },

    async saveSettings() {
      try {
        const res = await window.MDD_API.saveSettings(this.settingsState.form);
        if (res && res.settings) {
          this.settingsState.form = res.settings;
        }
        this.settingsState.saved = true;
        this.showToast(this.t('toast_saved'), 'ok');
        setTimeout(() => { this.settingsState.saved = false; }, 3000);
      } catch (err) {
        this._handleErr(err);
      }
    },

    async clearCache() {
      try {
        await window.MDD_API.clearCache();
        this.showToast(this.t('toast_cache_cleared'), 'ok');
        await this.fetchMetrics();
      } catch (err) {
        this._handleErr(err);
      }
    },

    async rebuildRegistry() {
      try {
        await window.MDD_API.rebuildRegistry();
        this.showToast(this.t('toast_reg_rebuilt'), 'ok');
        await this.fetchMetrics();
      } catch (err) {
        this._handleErr(err);
      }
    },

    confirmPruneLogs() {
      const days = Number(this.settingsState.form?.log_retention_days || 30);
      this.confirmModal = {
        open: true,
        title: this.t('set_prune_logs'),
        message: this.t('confirm_prune_logs'),
        confirmLabel: this.t('delete'),
        danger: true,
        busy: false,
        _action: async () => {
          this.confirmModal.busy = true;
          try {
            await window.MDD_API.pruneLogs(days);
            this.showToast(this.t('toast_logs_pruned'), 'ok');
            this.confirmModal.open = false;
            await this.fetchMetrics();
          } catch (err) {
            this._handleErr(err);
          } finally {
            this.confirmModal.busy = false;
          }
        }
      };
    },

    confirmClearAllLogs() {
      this.askConfirm({
        title: this.t('set_clear_all_logs'),
        message: this.t('confirm_clear_all_logs'),
        confirmLabel: this.t('delete'),
        danger: true,
        onConfirm: async () => {
          await window.MDD_API.clearAllLogs();
          this.showToast(this.t('toast_all_logs_cleared'), 'ok');
          this.confirmModal.open = false;
          await Promise.all([this.fetchMetrics({ force: true }), this.refreshActivity(1, { syncCounts: true })]);
        }
      });
    },

    askConfirm({ title, message, confirmLabel, danger = true, onConfirm }) {
      this.confirmModal = {
        open: true,
        title: title || this.t('confirm_title'),
        message: message || '',
        confirmLabel: confirmLabel || this.t('delete'),
        danger: Boolean(danger),
        busy: false,
        _action: async () => {
          this.confirmModal.busy = true;
          try {
            if (typeof onConfirm === 'function') await onConfirm();
          } catch (err) {
            this._handleErr(err);
          } finally {
            this.confirmModal.busy = false;
          }
        }
      };
    },

    async runConfirm() {
      if (typeof this.confirmModal._action === 'function' && !this.confirmModal.busy) {
        await this.confirmModal._action();
      }
    },

    closeAllOverlays() {
      this.traceDrawer.open = false;
      this.modelsState.drawerModel = null;
      this.providersState.channelDrawer = null;
      this.providersState.showChannelModal = false;
      this.confirmModal.open = false;
    },

    async openTrace(requestId, fallbackRow = null) {
      this.traceDrawer = {
        open: true,
        loading: Boolean(requestId),
        requestId: requestId || '',
        data: null,
        fallback: fallbackRow,
        error: ''
      };
      if (requestId) {
        try {
          const res = await window.MDD_API.trace(requestId);
          this.traceDrawer.data = res;
        } catch (err) {
          this.traceDrawer.error = err.message;
        } finally {
          this.traceDrawer.loading = false;
        }
      }
    },

    copyTraceJson() {
      const obj = this.traceDrawer.data || this.traceDrawer.fallback;
      if (!obj) return;
      this.copyText(JSON.stringify(obj, null, 2));
    }
  };
}
