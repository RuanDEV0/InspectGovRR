// Comportamentos compartilhados. As páginas funcionam sem JavaScript; aqui só há melhorias.
(() => {
    const storage = {
        get(key) { try { return sessionStorage.getItem(key); } catch { return null; } },
        set(key, value) { try { sessionStorage.setItem(key, value); } catch { /* armazenamento indisponível */ } },
    };

    const dialog = document.querySelector('[data-source-dialog]');
    if (dialog && typeof dialog.showModal === 'function') {
        const SEEN_KEY = 'source-notice-seen';
        document.querySelectorAll('[data-source-open]').forEach((trigger) => {
            trigger.hidden = false;
            if (trigger.tagName === 'A') {
                trigger.setAttribute('aria-haspopup', 'dialog');
                trigger.querySelector('[data-newtab-note]')?.remove();
            }
            trigger.addEventListener('click', (event) => {
                // Ctrl, Cmd ou Shift continuam abrindo o link da fonte.
                if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                event.preventDefault();
                dialog.showModal();
            });
        });
        dialog.addEventListener('close', () => storage.set(SEEN_KEY, '1'));
        dialog.addEventListener('click', (event) => {
            if (event.target === dialog) dialog.close();
        });
        if (!storage.get(SEEN_KEY)) dialog.showModal();
    }

    const header = document.querySelector('[data-site-header]');
    const toggle = document.querySelector('[data-nav-toggle]');
    if (header && toggle) {
        toggle.hidden = false;
        const setOpen = (open) => {
            toggle.setAttribute('aria-expanded', String(open));
            header.toggleAttribute('data-nav-open', open);
        };
        toggle.addEventListener('click', () => setOpen(toggle.getAttribute('aria-expanded') !== 'true'));
        document.addEventListener('keydown', (event) => {
            // Com um aviso aberto, o Esc é dele: o menu continua aberto e o foco volta ao botão.
            if (event.key === 'Escape' && header.hasAttribute('data-nav-open') && !document.querySelector('dialog[open]')) {
                setOpen(false);
                toggle.focus();
            }
        });
        const onScroll = () => header.toggleAttribute('data-scrolled', window.scrollY > 8);
        window.addEventListener('scroll', onScroll, { passive: true });
        onScroll();
    }

    // Lista de temas do header: fecha com Esc, ao clicar fora ou quando o foco sai.
    const themes = document.querySelector('[data-nav-themes]');
    if (themes) {
        const summary = themes.querySelector('summary');
        document.addEventListener('click', (event) => {
            if (!themes.contains(event.target)) themes.open = false;
        });
        themes.addEventListener('focusout', (event) => {
            if (event.relatedTarget && !themes.contains(event.relatedTarget)) themes.open = false;
        });
        themes.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && themes.open) {
                event.stopPropagation();
                themes.open = false;
                summary.focus();
            }
        });
    }

    // A trilha rola de lado em tela estreita: mostra a etapa atual, que é a última.
    document.querySelectorAll('.module-bar ol').forEach((list) => { list.scrollLeft = list.scrollWidth; });

    // Um link para um termo (/entenda/#empenho) ou para um item de "Como ler" abre a explicação dele.
    const openTarget = () => {
        const target = document.getElementById(location.hash.slice(1));
        const details = target && (target.matches('details') ? target : target.querySelector(':scope > details'));
        if (details) details.open = true;
    };
    window.addEventListener('hashchange', openTarget);
    openTarget();

    document.querySelectorAll('[data-filter-input]').forEach((input) => {
        const scope = document.querySelector(input.dataset.filterInput);
        const counter = document.querySelector(input.dataset.filterCount);
        if (!scope) return;
        const normalize = (text) => text.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
        const items = [...scope.querySelectorAll('[data-filter-item]')];
        const groups = [...scope.querySelectorAll('[data-filter-group]')];
        input.closest('[hidden]')?.removeAttribute('hidden');
        input.addEventListener('input', () => {
            const query = normalize(input.value.trim());
            let visible = 0;
            items.forEach((item) => {
                const match = !query || normalize(item.dataset.filterText).includes(query);
                item.hidden = !match;
                if (match) visible += 1;
            });
            groups.forEach((group) => {
                group.hidden = !group.querySelector('[data-filter-item]:not([hidden])');
            });
            if (counter) counter.textContent = query ? `${visible} de ${items.length} encontrados` : '';
        });
    });
})();
