/* Shared day agenda: poll a small revision, reload only when safe. */
(function () {
    'use strict';
    const status = document.getElementById('agendaLiveStatus');
    if (!status) return;
    const message = status.querySelector('[data-live-message]');
    const refresh = status.querySelector('[data-live-refresh]');
    const root = document.querySelector('.agenda-day-fullbleed');
    if (!root || !message || !refresh) return;
    const baseline = status.dataset.revision;
    const interval = 3000;
    const idleDelay = 1500;
    const positionKey = "sonrisarAgendaLivePosition";
    const loadedAt = Date.now();
    let lastInteraction = Date.now();
    let writes = 0;
    let submitting = false;
    let dragging = false;
    let pending = false;
    let stopped = false;
    let reloading = false;
    let inFlight = false;
    let timer;

    window.sonrisarAgendaLive = {
        beginWrite() { writes += 1; },
        endWrite() { writes = Math.max(0, writes - 1); lastInteraction = Date.now(); }
    };
    const touch = () => { lastInteraction = Date.now(); };
    ['pointerdown', 'keydown', 'input', 'change', 'touchstart', 'scroll'].forEach(event => {
        document.addEventListener(event, touch, {capture: true, passive: true});
    });
    document.addEventListener('dragstart', () => { dragging = true; touch(); }, true);
    document.addEventListener('dragend', () => { dragging = false; touch(); }, true);
    document.addEventListener('drop', () => { dragging = false; touch(); }, true);

    function editing() {
        const active = document.activeElement;
        if (active && active.id !== 'agendaPatientQuery' && active.matches('input:not([type="checkbox"]):not([type="radio"]), textarea, select, [contenteditable="true"]')) return true;
        // Never discard a grouped-payment selection during an automatic refresh.
        if (document.querySelector('input[name="cita"][form="cobro-agrupado-agenda"]:checked')) return true;
        // Protect open search results. A closed search is not an edit; its
        // text is restored alongside the position after a safe refresh.
        const query = document.getElementById('agendaPatientQuery');
        if (query && query.getAttribute('aria-expanded') === 'true') return true;
        return Boolean(document.querySelector('.modal.show, .offcanvas.show, .dropdown-menu.show, dialog[open], .select2-container--open'));
    }
    function blocked() {
        return submitting || writes > 0 || dragging || editing() || Boolean(root.querySelector('[aria-busy="true"], .dragging'));
    }
    function say(text, showButton = false) {
        const changed = message.textContent !== text || refresh.hidden === showButton;
        if (message.textContent !== text) message.textContent = text;
        refresh.hidden = !showButton;
        refresh.disabled = blocked();
        if (changed) window.dispatchEvent(new Event("resize"));
    }
    function savePosition() {
        const navigation = document.getElementById('agendaDayStickyNavigation');
        const edge = navigation ? navigation.getBoundingClientRect().bottom : 0;
        const anchor = Array.from(root.querySelectorAll('[id^="hora-"]')).find(element => {
            const bounds = element.getBoundingClientRect();
            return bounds.bottom > edge && bounds.top < window.innerHeight;
        });
        try {
            sessionStorage.setItem(positionKey, JSON.stringify({
                url: location.pathname + location.search,
                query: document.getElementById('agendaPatientQuery')?.value || '',
                x: window.scrollX, y: window.scrollY,
                target: anchor ? anchor.id : '',
                offset: anchor ? anchor.getBoundingClientRect().top : 0,
                guardadoEn: Date.now()
            }));
            return true;
        } catch (_) {
            return false;
        }
    }
    function restorePosition() {
        let saved;
        try {
            saved = JSON.parse(sessionStorage.getItem(positionKey));
            if (!saved || saved.url !== location.pathname + location.search) return;
            sessionStorage.removeItem(positionKey);
        } catch (_) { return; }
        if (!Number.isFinite(saved.guardadoEn) || Date.now() - saved.guardadoEn > 120000) return;
        const query = document.getElementById('agendaPatientQuery');
        if (query && !query.value && typeof saved.query === 'string') query.value = saved.query;
        requestAnimationFrame(() => requestAnimationFrame(() => {
            const anchor = saved.target && document.getElementById(saved.target);
            const y = anchor && Number.isFinite(saved.offset)
                ? window.scrollY + anchor.getBoundingClientRect().top - saved.offset : saved.y;
            window.scrollTo(Number.isFinite(saved.x) ? saved.x : 0, Number.isFinite(y) ? Math.max(0, y) : 0);
        }));
    }
    if (document.readyState === 'complete') restorePosition();
    else window.addEventListener('load', restorePosition, {once: true});
    document.addEventListener('submit', event => {
        if (event.target.id === 'agendaPatientSearch') return;
        submitting = true;
        setTimeout(() => { if (event.defaultPrevented) submitting = false; }, 0);
    }, true);

    function apply(manual = false) {
        if (reloading || stopped || !pending || blocked()) return false;
        if (!manual && Date.now() - lastInteraction < idleDelay) return false;
        // Avoid scroll jumps if the browser has disabled session storage.
        if (!savePosition() && !manual) {
            say('Hay cambios nuevos. Pulsá Actualizar ahora para verlos.', true);
            return false;
        }
        reloading = true;
        say('Actualizando agenda…');
        location.reload();
        return true;
    }
    function schedule() {
        clearTimeout(timer);
        if (!stopped && !reloading) timer = setTimeout(check, interval);
    }
    async function check() {
        if (stopped || reloading || inFlight) return;
        if (document.hidden || !navigator.onLine) {
            if (!navigator.onLine) say('Sin conexión. La agenda se actualizará al reconectar.');
            schedule();
            return;
        }
        inFlight = true;
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 10000);
        try {
            const response = await fetch(status.dataset.url, {
                credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
                headers: {'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest'}
            });
            if (response.redirected || response.status === 401 || response.status === 403) {
                stopped = true;
                say('Tu sesión terminó. Ingresá nuevamente.', true);
                refresh.disabled = false;
                refresh.textContent = 'Ingresar';
                return;
            }
            if (!response.ok) throw new Error('No se pudo comprobar la agenda');
            const data = await response.json();
            if (typeof data.revision !== 'string') throw new Error('Respuesta inválida');
            // Do not acknowledge a newer revision until its page has been loaded.
            // Cobros is a separate app. Refresh its existing cached summaries
            // once a minute as well, but only when interaction guards allow it.
            pending = data.revision !== baseline || Date.now() - loadedAt >= 60000;
            if (pending) {
                say('Hay cambios nuevos. La agenda se actualizará cuando termines.', true);
                apply();
            } else {
                say('Actualización automática activa');
            }
        } catch (_) {
            say('No se pudo comprobar la agenda. Se reintentará automáticamente.', pending);
        } finally {
            clearTimeout(timeout);
            inFlight = false;
            schedule();
        }
    }
    refresh.addEventListener('click', () => {
        if (stopped) {
            const url = new URL(status.dataset.loginUrl, location.origin);
            url.searchParams.set('next', location.pathname + location.search);
            location.assign(url.href);
        } else {
            apply(true);
        }
    });
    document.addEventListener('visibilitychange', () => {
        if (!document.hidden) { clearTimeout(timer); check(); }
    });
    window.addEventListener('online', () => { clearTimeout(timer); check(); });
    window.addEventListener('pagehide', () => { clearTimeout(timer); });
    window.addEventListener('pageshow', event => {
        if (event.persisted) { lastInteraction = Date.now(); check(); }
    });
    check();
})();
