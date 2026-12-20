/* ==========================================================================
   Tapiocaria Expresso — script.js
   Carrinho (localStorage), drawer, checkout, Pix (QR + copiar + expiração),
   redirecionamento Stripe, polling de status e links do WhatsApp.
   ========================================================================== */
(function () {
  'use strict';

  const CFG = window.TAPIOCA || {};
  const MENU = Array.isArray(CFG.menu) ? CFG.menu : [];
  const MENU_BY_ID = new Map(MENU.map(function (p) { return [p.id, p]; }));
  const STORE = CFG.store || {};
  const CART_KEY = 'tapiocaria_cart_v1';
  const MAX_QTY = 20;
  const MAX_ITEMS = 50;
  const PICKUP_KEY = CFG.pickupKey || 'Retirar no local';

  const $ = function (sel, root) { return (root || document).querySelector(sel); };
  const $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  function brl(cents) {
    return (Number(cents || 0) / 100).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
  }
  function pad2(n) { return String(n).padStart(2, '0'); }
  function digits(value) { return String(value == null ? '' : value).replace(/\D+/g, ''); }
  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  /* ======================================================================
     TOASTS
     ====================================================================== */
  function toast(message, type) {
    const region = $('#toastRegion');
    if (!region) return;
    const kind = type || 'info';
    const el = document.createElement('div');
    el.className = 'toast toast--' + kind;
    el.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    const icon = document.createElement('span');
    icon.className = 'toast__icon';
    icon.setAttribute('aria-hidden', 'true');
    icon.textContent = kind === 'success' ? '✓' : kind === 'error' ? '!' : 'i';
    const text = document.createElement('span');
    text.textContent = message;
    el.appendChild(icon);
    el.appendChild(text);
    region.appendChild(el);
    window.setTimeout(function () {
      el.classList.add('is-leaving');
      window.setTimeout(function () { el.remove(); }, 240);
    }, 2800);
  }

  /* ======================================================================
     CARRINHO
     ====================================================================== */
  let memoryCart = [];

  function sanitizeCart(raw) {
    const map = new Map();
    if (!Array.isArray(raw)) return [];
    let total = 0;
    for (const entry of raw) {
      if (!entry || typeof entry.id !== 'string' || !MENU_BY_ID.has(entry.id)) continue;
      let qty = Math.floor(Number(entry.qty) || 0);
      if (qty < 1) continue;
      const cur = map.get(entry.id) || 0;
      const room = MAX_ITEMS - total;
      if (room <= 0) break;
      const next = Math.min(MAX_QTY, cur + qty, cur + room);
      if (next > cur) {
        total += next - cur;
        map.set(entry.id, next);
      }
    }
    return MENU.filter(function (p) { return map.has(p.id); }).map(function (p) {
      return { id: p.id, qty: map.get(p.id) };
    });
  }

  function readCart() {
    try {
      const raw = window.localStorage.getItem(CART_KEY);
      return raw ? sanitizeCart(JSON.parse(raw)) : [];
    } catch (_err) {
      return memoryCart;
    }
  }

  function writeCart(next) {
    const clean = sanitizeCart(next);
    memoryCart = clean;
    try { window.localStorage.setItem(CART_KEY, JSON.stringify(clean)); } catch (_err) { /* modo privado */ }
    return clean;
  }

  let cart = readCart();
  let lastCount = cart.reduce(function (s, i) { return s + i.qty; }, 0);

  function cartLines(list) {
    return (list || cart).map(function (i) {
      const p = MENU_BY_ID.get(i.id);
      return { id: p.id, name: p.name, price: p.price, image: p.image, category: p.category, qty: i.qty, lineTotal: p.price * i.qty };
    });
  }
  function cartCount(list) { return (list || cart).reduce(function (s, i) { return s + i.qty; }, 0); }
  function cartSubtotal(list) { return cartLines(list).reduce(function (s, l) { return s + l.lineTotal; }, 0); }
  function qtyOf(id) { const it = cart.find(function (i) { return i.id === id; }); return it ? it.qty : 0; }

  function setQty(id, qty) {
    const p = MENU_BY_ID.get(id);
    if (!p) return { ok: false, message: 'Produto indisponível.' };
    const q = Math.floor(Number(qty) || 0);
    const others = cart.reduce(function (s, i) { return i.id === id ? s : s + i.qty; }, 0);
    if (q <= 0) {
      cart = writeCart(cart.filter(function (i) { return i.id !== id; }));
      return { ok: true, removed: true };
    }
    if (q > MAX_QTY) return { ok: false, message: 'Máximo de ' + MAX_QTY + ' unidades por item.' };
    if (others + q > MAX_ITEMS) return { ok: false, message: 'Máximo de ' + MAX_ITEMS + ' itens por pedido.' };
    let found = false;
    const next = cart.map(function (i) {
      if (i.id === id) { found = true; return { id: id, qty: q }; }
      return i;
    });
    if (!found) next.push({ id: id, qty: q });
    cart = writeCart(next);
    return { ok: true, qty: q };
  }

  function addItem(id, delta) {
    const p = MENU_BY_ID.get(id);
    if (!p) return { ok: false, message: 'Produto indisponível.' };
    return setQty(id, qtyOf(id) + (delta || 1));
  }

  function clearCart(silent) {
    if (!cart.length) return;
    cart = writeCart([]);
    renderCart();
    if (!silent) toast('Carrinho limpo.', 'info');
  }

  /* ----------------------------------------------------------------------
     WhatsApp
     ---------------------------------------------------------------------- */
  function waUrl(text) {
    return 'https://wa.me/' + String(STORE.whatsapp || '').replace(/\D+/g, '') + '?text=' + encodeURIComponent(text);
  }
  function cartWaText() {
    const intro = 'Olá! Gostaria de fazer um pedido na Tapiocaria Expresso.';
    const lines = cartLines();
    if (!lines.length) return intro + ' Pode me ajudar a escolher?';
    const body = lines.map(function (l) { return '• ' + l.qty + 'x ' + l.name + ' — ' + brl(l.lineTotal); }).join('\n');
    return intro + '\n\n' + body + '\n\nSubtotal: ' + brl(cartSubtotal()) +
      '\n(Os valores finais e a taxa de entrega são confirmados no site.)';
  }
  function orderWaText(wa) {
    const parts = ['Olá! Quero falar sobre o meu pedido ' + wa.code + ' na Tapiocaria Expresso.'];
    if (Array.isArray(wa.items) && wa.items.length) parts.push(wa.items.join('\n'));
    if (wa.total) parts.push(wa.total);
    if (wa.payment) parts.push('Pagamento: ' + wa.payment);
    if (wa.status) parts.push('Status: ' + wa.status);
    if (wa.tracking_url) parts.push('Acompanhar: ' + wa.tracking_url);
    return parts.join('\n\n');
  }
  function updateWaLinks() {
    $$('[data-wa-link]').forEach(function (a) {
      const mode = a.getAttribute('data-wa-mode');
      if (mode === 'order') {
        if (CFG.order && CFG.order.wa) a.href = waUrl(orderWaText(CFG.order.wa));
      } else {
        a.href = waUrl(cartWaText());
      }
    });
  }

  /* ----------------------------------------------------------------------
     Renderização do carrinho
     ---------------------------------------------------------------------- */
  const ICON_TRASH = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16"/><path d="M10 11v6M14 11v6"/><path d="M6 7l1 12.5A2 2 0 0 0 9 21h6a2 2 0 0 0 2-1.5L18 7"/><path d="M9 7V4.5A1.5 1.5 0 0 1 10.5 3h3A1.5 1.5 0 0 1 15 4.5V7"/></svg>';

  function cartItemHtml(l) {
    const name = esc(l.name);
    return '' +
      '<li class="cart-item" data-cart-item="' + esc(l.id) + '">' +
        '<img class="cart-item__img" src="' + esc(l.image) + '" alt="" width="68" height="68" loading="lazy">' +
        '<div class="cart-item__info">' +
          '<span class="cart-item__name">' + name + '</span>' +
          '<span class="cart-item__unit">' + brl(l.price) + ' cada</span>' +
          '<div class="cart-item__qty" role="group" aria-label="Quantidade de ' + name + '">' +
            '<button class="qty-btn" type="button" data-cart-minus="' + esc(l.id) + '" aria-label="Diminuir quantidade de ' + name + '">−</button>' +
            '<output aria-live="polite">' + l.qty + '</output>' +
            '<button class="qty-btn" type="button" data-cart-plus="' + esc(l.id) + '" aria-label="Aumentar quantidade de ' + name + '"' + (l.qty >= MAX_QTY ? ' disabled' : '') + '>+</button>' +
          '</div>' +
        '</div>' +
        '<div class="cart-item__side">' +
          '<span class="cart-item__total">' + brl(l.lineTotal) + '</span>' +
          '<button class="cart-item__remove" type="button" data-cart-remove="' + esc(l.id) + '" aria-label="Remover ' + name + ' do carrinho">' + ICON_TRASH + '</button>' +
        '</div>' +
      '</li>';
  }

  function stepperHtml(l) {
    const name = esc(l.name);
    return '' +
      '<div class="qty-stepper" role="group" aria-label="Quantidade de ' + name + ' no carrinho">' +
        '<button class="qty-btn" type="button" data-card-minus="' + esc(l.id) + '" aria-label="Diminuir quantidade de ' + name + '">−</button>' +
        '<output aria-live="polite">' + l.qty + '</output>' +
        '<button class="qty-btn" type="button" data-card-plus="' + esc(l.id) + '" aria-label="Aumentar quantidade de ' + name + '"' + (l.qty >= MAX_QTY ? ' disabled' : '') + '>+</button>' +
      '</div>';
  }

  function renderCardActions() {
    $$('[data-card-actions]').forEach(function (box) {
      if (!box.dataset.idleHtml) box.dataset.idleHtml = box.innerHTML;
      const id = box.getAttribute('data-card-actions');
      const qty = qtyOf(id);
      if (!qty) {
        if (box.dataset.mode !== 'idle') {
          box.innerHTML = box.dataset.idleHtml;
          box.dataset.mode = 'idle';
          box.dataset.qty = '0';
        }
        return;
      }
      if (box.dataset.mode === 'stepper' && box.dataset.qty === String(qty)) return;
      box.innerHTML = stepperHtml({ id: id, qty: qty, name: (MENU_BY_ID.get(id) || {}).name || '' });
      box.dataset.mode = 'stepper';
      box.dataset.qty = String(qty);
    });
  }

  function renderCart() {
    const lines = cartLines();
    const count = cartCount();
    const subtotal = cartSubtotal();

    $$('[data-cart-count]').forEach(function (el) {
      el.textContent = String(count);
      if (count !== lastCount) {
        el.classList.remove('is-bump');
        void el.offsetWidth;
        el.classList.add('is-bump');
      }
    });
    lastCount = count;

    const drawer = $('#cartDrawer');
    if (drawer) {
      const list = $('[data-cart-list]', drawer);
      const empty = $('[data-cart-empty]', drawer);
      const foot = $('[data-cart-foot]', drawer);
      const headline = $('[data-cart-headline]', drawer);
      const subtotalEl = $('[data-cart-subtotal]', drawer);
      if (list) list.innerHTML = lines.map(cartItemHtml).join('');
      if (empty) empty.hidden = lines.length > 0;
      if (foot) foot.hidden = lines.length === 0;
      if (headline) headline.textContent = count === 0 ? 'Nenhum item por enquanto' : (count === 1 ? '1 item no carrinho' : count + ' itens no carrinho');
      if (subtotalEl) subtotalEl.textContent = brl(subtotal);
    }

    const bar = $('[data-mobile-bar]');
    if (bar) {
      bar.hidden = count === 0;
      const barCount = $('[data-bar-count]', bar);
      const barTotal = $('[data-bar-total]', bar);
      if (barCount) barCount.textContent = count === 1 ? '1 item' : count + ' itens';
      if (barTotal) barTotal.textContent = brl(subtotal);
    }
    if (document.body) document.body.classList.toggle('has-mobile-bar', !!bar && count > 0);

    renderCardActions();
    updateWaLinks();
    if (document.body && document.body.dataset.page === 'checkout') renderCheckoutSummary();
  }

  /* ----------------------------------------------------------------------
     Drawer
     ---------------------------------------------------------------------- */
  let drawerLastFocus = null;
  let drawerHideTimer = null;

  function openDrawer() {
    const drawer = $('#cartDrawer');
    if (!drawer) return;
    const overlay = $('.drawer-overlay');
    window.clearTimeout(drawerHideTimer);
    drawerLastFocus = document.activeElement;
    if (overlay) overlay.hidden = false;
    void drawer.offsetWidth;
    drawer.classList.add('is-open');
    if (overlay) overlay.classList.add('is-visible');
    drawer.setAttribute('aria-hidden', 'false');
    document.body.classList.add('drawer-open');
    const closeBtn = $('.icon-btn', drawer);
    if (closeBtn) closeBtn.focus({ preventScroll: true });
  }

  function closeDrawer() {
    const drawer = $('#cartDrawer');
    if (!drawer || !drawer.classList.contains('is-open')) return;
    const overlay = $('.drawer-overlay');
    drawer.classList.remove('is-open');
    if (overlay) overlay.classList.remove('is-visible');
    drawer.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('drawer-open');
    drawerHideTimer = window.setTimeout(function () { if (overlay && !drawer.classList.contains('is-open')) overlay.hidden = true; }, 300);
    if (drawerLastFocus && typeof drawerLastFocus.focus === 'function') drawerLastFocus.focus({ preventScroll: true });
  }

  /* ----------------------------------------------------------------------
     Filtro de categorias
     ---------------------------------------------------------------------- */
  function initFilters() {
    const chips = $$('.category-filter .chip');
    if (!chips.length) return;
    chips.forEach(function (chip) {
      chip.addEventListener('click', function () {
        const filter = chip.getAttribute('data-filter') || 'todos';
        chips.forEach(function (c) {
          const active = c === chip;
          c.classList.toggle('is-active', active);
          c.setAttribute('aria-selected', active ? 'true' : 'false');
        });
        $$('.menu-group').forEach(function (group) {
          const groupMatch = filter === 'todos' || group.getAttribute('data-group') === filter;
          group.classList.toggle('is-hidden', !groupMatch);
          $$('.product-card', group).forEach(function (card) {
            const cardMatch = filter === 'todos' || card.getAttribute('data-category') === filter;
            card.classList.toggle('is-hidden', !(groupMatch && cardMatch));
          });
        });
      });
    });
  }

  /* ======================================================================
     CHECKOUT
     ====================================================================== */
  const payState = { busy: false };

  function currentFee() {
    const select = $('#neighborhood');
    if (!select || !select.value) return null;
    const opt = select.options[select.selectedIndex];
    const fee = Number(opt && opt.getAttribute('data-fee'));
    return Number.isFinite(fee) ? fee : 0;
  }
  function selectedPickup() {
    const select = $('#neighborhood');
    return !!select && select.value === PICKUP_KEY;
  }
  function checkoutTotal() {
    const fee = currentFee();
    return cartSubtotal() + (fee == null ? 0 : fee);
  }

  function setText(sel, text) {
    $$(sel).forEach(function (el) { el.textContent = text; });
  }

  function renderCheckoutSummary() {
    if (!$('#checkoutForm')) return;
    const lines = cartLines();
    const emptyBox = $('[data-checkout-empty]');
    const grid = $('[data-checkout-grid]');
    const isEmpty = lines.length === 0;
    if (emptyBox) emptyBox.hidden = !isEmpty;
    if (grid) grid.hidden = isEmpty;

    const itemsEl = $('[data-summary-items]');
    if (itemsEl) {
      itemsEl.innerHTML = lines.map(function (l) {
        return '<li class="summary-item"><span class="summary-item__qty">' + l.qty + 'x</span>' +
          '<span class="summary-item__name">' + esc(l.name) + '</span><strong>' + brl(l.lineTotal) + '</strong></li>';
      }).join('');
    }

    const subtotal = cartSubtotal();
    const fee = currentFee();
    setText('[data-summary-subtotal]', brl(subtotal));
    setText('[data-summary-fee]', fee == null ? 'a calcular' : (fee === 0 ? 'Grátis' : brl(fee)));
    setText('[data-summary-total]', brl(subtotal + (fee == null ? 0 : fee)));
    setText('[data-pay-total]', brl(subtotal + (fee == null ? 0 : fee)));
  }

  function setFieldError(name, message) {
    const p = $('[data-error-for="' + name + '"]');
    const input = document.getElementById(name);
    if (p) p.textContent = message || '';
    if (input) {
      input.classList.toggle('is-invalid', !!message);
      if (message) input.setAttribute('aria-invalid', 'true'); else input.removeAttribute('aria-invalid');
      if (p) {
        if (!p.id) p.id = 'erro-' + name;
        input.setAttribute('aria-describedby', p.id);
      }
    }
  }

  function setFormError(message) {
    const el = $('[data-form-error]');
    if (!el) return;
    el.textContent = message || '';
    el.hidden = !message;
  }

  function maskPhone(value) {
    const d = digits(value).slice(0, 11);
    if (!d) return '';
    if (d.length <= 2) return '(' + d;
    if (d.length <= 6) return '(' + d.slice(0, 2) + ') ' + d.slice(2);
    if (d.length <= 10) return '(' + d.slice(0, 2) + ') ' + d.slice(2, 6) + '-' + d.slice(6);
    return '(' + d.slice(0, 2) + ') ' + d.slice(2, 7) + '-' + d.slice(7);
  }

  function validateCheckout() {
    const errors = {};
    const name = ($('#name').value || '').trim().replace(/\s+/g, ' ');
    if (name.length < 2) errors.name = 'Informe seu nome completo.';

    const phone = digits($('#phone').value);
    if (phone.length < 10 || phone.length > 11) errors.phone = 'Informe um WhatsApp válido com DDD, ex.: (11) 91234-5678.';
    else if (phone.slice(0, 2) === '00' || phone[2] === '0') errors.phone = 'Informe um WhatsApp válido com DDD.';

    const email = ($('#email').value || '').trim();
    if (email && !/^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$/.test(email)) errors.email = 'Informe um e-mail válido ou deixe o campo em branco.';

    const neighborhood = $('#neighborhood').value;
    if (!neighborhood) errors.neighborhood = 'Selecione o bairro ou a opção de retirada.';

    const pickup = neighborhood === PICKUP_KEY;
    const address = ($('#address').value || '').trim();
    if (neighborhood && !pickup && address.length < 5) errors.address = 'Informe o endereço completo com rua e número.';

    if (!cartLines().length) errors.cart = 'Seu carrinho está vazio. Escolha seus itens no cardápio para continuar.';

    ['name', 'phone', 'email', 'neighborhood', 'address'].forEach(function (n) {
      setFieldError(n, errors[n] || (n === 'address' && pickup ? '' : ''));
    });
    return { valid: Object.keys(errors).length === 0, errors: errors };
  }

  function onNeighborhoodChange() {
    const select = $('#neighborhood');
    const addressBlock = $('[data-address-block]');
    const addressInput = $('#address');
    const pickupBox = $('[data-pickup-box]');
    const etaHint = $('[data-eta-hint]');
    const pickup = selectedPickup();
    const chosen = !!select.value;
    const fee = currentFee();

    if (addressBlock) addressBlock.hidden = pickup;
    if (pickupBox) pickupBox.hidden = !pickup;
    if (addressInput) {
      addressInput.disabled = pickup;
      addressInput.required = chosen && !pickup;
    }
    if (etaHint) {
      etaHint.hidden = !chosen || pickup;
      if (chosen && !pickup) {
        etaHint.textContent = 'Entrega estimada em 30 a 45 minutos • Taxa para ' + select.value + ': ' + (fee === 0 ? 'grátis' : brl(fee)) + '.';
      }
    }
    setFieldError('neighborhood', '');
    if (pickup) setFieldError('address', '');
    renderCheckoutSummary();
  }

  function restorePayButtons() {
    $$('[data-pay]').forEach(function (b) {
      const kind = b.getAttribute('data-pay');
      const available = kind === 'pix' ? !!CFG.pixAvailable : !!CFG.cardAvailable;
      b.disabled = !available || pixState.open || payState.busy;
    });
  }

  function setPayLoading(active, button) {
    $$('[data-pay]').forEach(function (b) {
      b.classList.toggle('is-loading', active && b === button);
    });
  }

  async function startPayment(method, button) {
    if (payState.busy) return;
    if (method === 'pix' && !CFG.pixAvailable) { toast('Pagamento com Pix indisponível no momento.', 'error'); return; }
    if (method === 'card' && !CFG.cardAvailable) { toast('Pagamento com cartão indisponível no momento.', 'error'); return; }
    if (!cartLines().length) { renderCheckoutSummary(); toast('Seu carrinho está vazio. Escolha seus itens no cardápio.', 'error'); return; }

    const v = validateCheckout();
    if (!v.valid) {
      setFormError('');
      const first = ['name', 'phone', 'email', 'neighborhood', 'address'].find(function (n) { return v.errors[n]; });
      const el = first ? document.getElementById(first) : null;
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        el.focus({ preventScroll: true });
      }
      toast(v.errors.cart || 'Confira os campos destacados para continuar.', 'error');
      return;
    }

    setFormError('');
    payState.busy = true;
    restorePayButtons();
    setPayLoading(true, button);

    const payload = {
      name: ($('#name').value || '').trim(),
      phone: digits($('#phone').value),
      email: ($('#email').value || '').trim(),
      neighborhood: $('#neighborhood').value,
      address: ($('#address').value || '').trim(),
      payment_method: method,
      items: cart.map(function (i) { return { id: i.id, qty: i.qty }; })
    };

    try {
      const res = await fetch('/api/orders', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        body: JSON.stringify(payload)
      });
      let data = null;
      try { data = await res.json(); } catch (_err) { data = null; }

      if (!res.ok || !data || !data.ok) {
        const msg = (data && data.error) || 'Não foi possível iniciar o pagamento. Tente novamente em instantes.';
        setFormError(msg);
        toast(msg, 'error');
        return;
      }

      if (data.payment_method === 'card' && data.checkout_url) {
        // Redireciona para o Checkout seguro da Stripe (não limpa o carrinho:
        // se o cliente cancelar, volta com ?cancelado=1 e o carrinho continua salvo).
        toast('Redirecionando para o pagamento seguro da Stripe…', 'info');
        window.location.assign(data.checkout_url);
        return;
      }

      if (data.payment_method === 'pix' && data.pix) {
        openPixModal({
          orderId: data.order_id,
          amount: checkoutTotal(),
          pix: data.pix,
          statusUrl: data.status_url,
          successUrl: data.success_url,
          trackingUrl: data.tracking_url
        });
      }
    } catch (_err) {
      const msg = 'Sem conexão com o servidor. Verifique sua internet e tente novamente.';
      setFormError(msg);
      toast(msg, 'error');
    } finally {
      payState.busy = false;
      setPayLoading(false, button);
      restorePayButtons();
    }
  }

  function initCheckout() {
    const form = $('#checkoutForm');
    if (!form) return;

    // Enter em um campo não deve recarregar a página.
    form.addEventListener('submit', function (ev) { ev.preventDefault(); });

    const phone = $('#phone');
    if (phone) {
      phone.addEventListener('input', function () {
        const pos = phone.selectionStart;
        const before = phone.value.length;
        phone.value = maskPhone(phone.value);
        if (pos === before && document.activeElement === phone) {
          phone.setSelectionRange(phone.value.length, phone.value.length);
        }
        setFieldError('phone', '');
      });
    }

    ['name', 'email', 'address'].forEach(function (id) {
      const el = document.getElementById(id);
      if (el) el.addEventListener('input', function () { setFieldError(id, ''); setFormError(''); });
    });

    const select = $('#neighborhood');
    if (select) select.addEventListener('change', onNeighborhoodChange);

    $$('[data-pay]', form).forEach(function (btn) {
      btn.addEventListener('click', function () { startPayment(btn.getAttribute('data-pay'), btn); });
    });

    onNeighborhoodChange();
    restorePayButtons();
  }

  /* ======================================================================
     PIX — QR Code, copia e cola, timer de expiração e polling
     ====================================================================== */
  const pixState = {
    open: false, orderId: null, statusUrl: null, successUrl: null, trackingUrl: null,
    deadline: 0, timerId: null, pollId: null, expired: false, paid: false,
    checking: false, lastFocus: null, redirecting: false
  };

  function setPixStatus(text, kind) {
    const box = $('[data-pix-status]');
    const txt = $('[data-pix-status-text]');
    if (box) {
      box.classList.toggle('is-paid', kind === 'paid');
      box.classList.toggle('is-error', kind === 'error');
    }
    if (txt) txt.textContent = text;
  }

  function stopPixTimers() {
    if (pixState.timerId) { window.clearInterval(pixState.timerId); pixState.timerId = null; }
    if (pixState.pollId) { window.clearInterval(pixState.pollId); pixState.pollId = null; }
  }

  function startPixTimers() {
    stopPixTimers();
    if (!pixState.open || pixState.paid) return;
    pixState.timerId = window.setInterval(updatePixTimer, 250);
    pixState.pollId = window.setInterval(function () {
      if (document.visibilityState === 'visible') checkPixStatus(false);
    }, 3000);
  }

  function updatePixTimer() {
    if (!pixState.open || pixState.paid) return;
    const remaining = Math.max(0, Math.ceil((pixState.deadline - Date.now()) / 1000));
    const timeEl = $('[data-pix-time]');
    const timer = $('[data-pix-timer]');
    if (timeEl) timeEl.textContent = pad2(Math.floor(remaining / 60)) + ':' + pad2(remaining % 60);
    if (timer) timer.classList.toggle('is-urgent', remaining > 0 && remaining <= 60);
    if (remaining <= 0 && !pixState.expired) expirePix();
  }

  function expirePix() {
    pixState.expired = true;
    if (pixState.timerId) { window.clearInterval(pixState.timerId); pixState.timerId = null; }
    if (pixState.pollId) { window.clearInterval(pixState.pollId); pixState.pollId = null; }
    const timer = $('[data-pix-timer]');
    const timeEl = $('[data-pix-time]');
    if (timer) { timer.classList.remove('is-urgent'); timer.classList.add('is-expired'); }
    if (timeEl) timeEl.textContent = '00:00';
    const expiredBox = $('[data-pix-expired]');
    if (expiredBox) {
      expiredBox.hidden = false;
      // Leva o aviso e o botão "Gerar novo Pix" para a área visível do modal.
      window.setTimeout(function () {
        if (pixState.open && typeof expiredBox.scrollIntoView === 'function') {
          expiredBox.scrollIntoView({ block: 'center', behavior: 'smooth' });
        }
      }, 60);
    }
    $$('[data-pix-copy]').forEach(function (b) { b.disabled = true; });
    setPixStatus('O tempo para pagar este Pix expirou. Gere um novo código para continuar.', 'error');
  }

  function applyPixData(pix) {
    const img = $('[data-pix-qr]');
    const frame = img ? img.closest('.pix-qr-frame') : null;
    const b64 = (pix && pix.qr_code_base64) || '';
    if (img) {
      if (b64) {
        img.src = 'data:image/png;base64,' + b64;
        img.hidden = false;
        if (frame) frame.hidden = false;
      } else {
        img.removeAttribute('src');
        img.hidden = true;
        if (frame) frame.hidden = true;
      }
    }
    const code = $('[data-pix-code]');
    if (code) code.value = (pix && pix.copy_paste) || '';

    $$('[data-pix-copy], [data-pix-renew], [data-pix-check]').forEach(function (b) { b.disabled = false; });
    $$('[data-pix-copy]').forEach(function (b) { b.disabled = !(pix && pix.copy_paste); });
    const copyLabel = $('[data-pix-copy-label]');
    if (copyLabel) copyLabel.textContent = 'Copiar código';

    pixState.expired = false;
    pixState.paid = false;
    pixState.redirecting = false;

    const expiredBox = $('[data-pix-expired]');
    if (expiredBox) expiredBox.hidden = true;
    const timer = $('[data-pix-timer]');
    if (timer) { timer.classList.remove('is-urgent', 'is-expired'); timer.hidden = false; }

    const seconds = Math.max(0, Math.floor(Number(pix && pix.expires_in) || 0));
    pixState.deadline = Date.now() + seconds * 1000;
    setPixStatus('Aguardando a confirmação do pagamento…', 'pending');
    updatePixTimer();
    if (!pixState.expired) startPixTimers();
  }

  function openPixModal(info) {
    const modal = $('[data-pix-modal]');
    if (!modal) return;
    pixState.orderId = info.orderId;
    pixState.statusUrl = info.statusUrl;
    pixState.successUrl = info.successUrl;
    pixState.trackingUrl = info.trackingUrl;
    pixState.lastFocus = document.activeElement;

    setText('[data-pix-order]', '#' + info.orderId);
    setText('[data-pix-amount]', brl(info.amount));
    pixState.open = true;
    applyPixData(info.pix);

    modal.hidden = false;
    void modal.offsetWidth;
    modal.classList.add('is-visible');
    document.body.classList.add('modal-open');
    restorePayButtons();

    const dialog = $('.pix-modal', modal);
    if (dialog) window.setTimeout(function () { dialog.focus({ preventScroll: true }); }, 60);
    checkPixStatus(false);
  }

  function closePixModal(silent) {
    const modal = $('[data-pix-modal]');
    if (!modal || !pixState.open) return;
    const wasPaid = pixState.paid;
    pixState.open = false;
    stopPixTimers();
    modal.classList.remove('is-visible');
    document.body.classList.remove('modal-open');
    window.setTimeout(function () { if (!pixState.open) modal.hidden = true; }, 260);
    restorePayButtons();
    if (pixState.lastFocus && typeof pixState.lastFocus.focus === 'function') {
      pixState.lastFocus.focus({ preventScroll: true });
    }
    if (!wasPaid && !silent) {
      toast('Pix cancelado. Seu carrinho continua salvo para quando quiser.', 'info');
    }
  }

  function onPixPaid(data) {
    if (pixState.paid) return;
    pixState.paid = true;
    pixState.redirecting = true;
    stopPixTimers();
    setPixStatus('Pagamento confirmado! Estamos preparando seu pedido…', 'paid');
    const expiredBox = $('[data-pix-expired]');
    if (expiredBox) expiredBox.hidden = true;
    const timer = $('[data-pix-timer]');
    if (timer) { timer.classList.remove('is-urgent'); timer.classList.add('is-expired'); }
    const timeEl = $('[data-pix-time]');
    if (timeEl) timeEl.textContent = 'Pago';
    $$('[data-pix-copy], [data-pix-renew], [data-pix-check]').forEach(function (b) { b.disabled = true; });
    clearCart(true);
    toast('Pagamento Pix confirmado!', 'success');
    const target = (data && data.success_url) || pixState.successUrl || '/';
    window.setTimeout(function () { window.location.assign(target); }, 1100);
  }

  async function checkPixStatus(manual) {
    if (!pixState.open || !pixState.statusUrl || pixState.paid || pixState.checking) return;
    pixState.checking = true;
    const box = $('[data-pix-status]');
    if (manual) setPixStatus('Consultando o Mercado Pago…', 'pending');
    try {
      const res = await fetch(pixState.statusUrl, { headers: { 'Accept': 'application/json' }, cache: 'no-store' });
      if (!res.ok) throw new Error('http ' + res.status);
      const data = await res.json();
      if (!pixState.open || pixState.paid) return;
      if (!data || !data.ok) throw new Error('bad payload');
      const st = data.status;

      if (st && st !== 'PENDENTE' && st !== 'CANCELADO') {
        onPixPaid(data);
        return;
      }
      if (st === 'CANCELADO') {
        stopPixTimers();
        setPixStatus('Este pedido foi cancelado. Feche esta janela e fale com a loja se precisar de ajuda.', 'error');
        return;
      }

      // Ainda pendente: mantém o relógio alinhado com o servidor.
      if (typeof data.pix_expires_in === 'number' && !pixState.expired) {
        const serverLeft = Math.max(0, Math.floor(data.pix_expires_in));
        const localLeft = Math.max(0, Math.ceil((pixState.deadline - Date.now()) / 1000));
        if (Math.abs(serverLeft - localLeft) > 6) {
          pixState.deadline = Date.now() + serverLeft * 1000;
          updatePixTimer();
          if (pixState.expired) return;
        }
      }
      if (manual) {
        setPixStatus(
          pixState.expired
            ? 'Ainda não há pagamento para este Pix expirado. Gere um novo código para pagar.'
            : 'Ainda não recebemos a confirmação. Se você acabou de pagar, aguarde alguns segundos — verificamos sozinhos.',
          pixState.expired ? 'error' : 'pending'
        );
      } else if (box && box.classList.contains('is-error') && !pixState.expired) {
        setPixStatus('Aguardando a confirmação do pagamento…', 'pending');
      }
    } catch (_err) {
      if (manual && pixState.open && !pixState.paid) {
        setPixStatus('Não conseguimos consultar a confirmação agora. Verifique sua conexão — tentaremos novamente em instantes.', 'error');
      }
    } finally {
      pixState.checking = false;
    }
  }

  async function renewPix(btn) {
    if (!pixState.orderId || pixState.paid || btn.disabled) return;
    const original = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Gerando novo Pix…';
    try {
      const res = await fetch('/api/orders/' + encodeURIComponent(pixState.orderId) + '/pix', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        body: '{}'
      });
      const data = await res.json().catch(function () { return null; });
      if (!res.ok || !data || !data.ok) {
        setPixStatus((data && data.error) || 'Não foi possível gerar um novo Pix. Tente novamente.', 'error');
        return;
      }
      if (data.already_paid) { onPixPaid(data); return; }
      applyPixData(data.pix);
      toast('Novo QR Code Pix gerado. Ele vale por mais ' + (CFG.pixMinutes || 15) + ' minutos.', 'success');
      checkPixStatus(false);
    } catch (_err) {
      setPixStatus('Sem conexão com o servidor para gerar um novo Pix. Tente novamente.', 'error');
    } finally {
      btn.disabled = false;
      btn.textContent = original;
    }
  }

  async function copyPixCode(btn) {
    const code = $('[data-pix-code]');
    if (!code || !code.value) return;
    const label = $('[data-pix-copy-label]', btn) || $('[data-pix-copy-label]');
    let ok = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(code.value);
        ok = true;
      }
    } catch (_err) { ok = false; }
    if (!ok) {
      try {
        code.focus({ preventScroll: true });
        code.select();
        code.setSelectionRange(0, code.value.length);
        ok = document.execCommand('copy');
      } catch (_err) { ok = false; }
    }
    if (ok) {
      if (label) {
        label.textContent = 'Código copiado!';
        window.setTimeout(function () { label.textContent = 'Copiar código'; }, 2600);
      }
      toast('Código Pix copiado. Cole no app do seu banco.', 'success');
    } else {
      toast('Não foi possível copiar automaticamente. Selecione o código e copie manualmente.', 'error');
    }
  }

  function initPixModal() {
    const modal = $('[data-pix-modal]');
    if (!modal) return;
    modal.addEventListener('click', function (ev) {
      if (ev.target === modal && !pixState.redirecting) closePixModal();
    });
    const code = $('[data-pix-code]');
    if (code) {
      code.addEventListener('focus', function () { code.select(); });
    }
  }

  /* ======================================================================
     PÁGINAS DE SUCESSO E ACOMPANHAMENTO
     ====================================================================== */
  function initSuccessCleanup() {
    const page = document.body ? document.body.dataset.page : '';
    const o = CFG.order;
    if (page === 'sucesso' && o && o.status && o.status !== 'PENDENTE' && o.status !== 'CANCELADO') {
      clearCart(true);
    }
  }

  function initSuccessPending() {
    const box = $('[data-success-pending]');
    if (!box) return;
    const statusUrl = box.getAttribute('data-status-url') || (CFG.order && CFG.order.status_url);
    if (!statusUrl) return;
    const btn = $('[data-recheck]', box);
    let checking = false;
    let done = false;

    async function check() {
      if (checking || done) return;
      checking = true;
      try {
        const res = await fetch(statusUrl, { headers: { 'Accept': 'application/json' }, cache: 'no-store' });
        if (res.ok) {
          const data = await res.json();
          if (data && data.ok && data.status && data.status !== 'PENDENTE') {
            done = true;
            window.location.reload();
          }
        }
      } catch (_err) { /* tenta de novo no próximo ciclo */ }
      finally { checking = false; }
    }

    window.setInterval(function () {
      if (document.visibilityState === 'visible') check();
    }, 3000);
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') check();
    });
    if (btn) {
      btn.addEventListener('click', async function () {
        if (btn.disabled) return;
        const original = btn.textContent;
        btn.disabled = true;
        btn.textContent = 'Verificando…';
        await check();
        if (!done) {
          btn.disabled = false;
          btn.textContent = original;
          toast('Ainda aguardando a confirmação do pagamento. Assim que chegar, a página atualiza sozinha.', 'info');
        }
      });
    }
    check();
  }

  function initTrackPage() {
    const main = $('[data-track-page]');
    if (!main) return;
    const statusUrl = main.getAttribute('data-status-url');
    const initial = main.getAttribute('data-status');
    if (!statusUrl || !initial) return;
    if (initial === 'ENTREGUE' || initial === 'CANCELADO') return;

    let checking = false;
    let done = false;
    async function check() {
      if (checking || done) return;
      checking = true;
      try {
        const res = await fetch(statusUrl, { headers: { 'Accept': 'application/json' }, cache: 'no-store' });
        if (res.ok) {
          const data = await res.json();
          if (data && data.ok && data.status && data.status !== initial) {
            done = true;
            window.location.reload();
          }
        }
      } catch (_err) { /* tenta de novo no próximo ciclo */ }
      finally { checking = false; }
    }
    const period = initial === 'PENDENTE' ? 4000 : 8000;
    window.setInterval(function () {
      if (document.visibilityState === 'visible') check();
    }, period);
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') check();
    });
  }

  /* ======================================================================
     EVENTOS GLOBAIS (delegação de cliques e teclado)
     ====================================================================== */
  function handleAdd(btn) {
    const id = btn.getAttribute('data-add');
    const res = addItem(id, 1);
    if (!res.ok) { toast(res.message || 'Não foi possível adicionar.', 'error'); return; }
    const p = MENU_BY_ID.get(id);
    toast((p ? p.name : 'Item') + ' adicionado ao carrinho.', 'success');
    renderCart();
  }

  function handleStepper(id, nextQty, focusSel, removedMsg) {
    const res = setQty(id, nextQty);
    if (!res.ok) { toast(res.message || 'Não foi possível atualizar a quantidade.', 'error'); return; }
    renderCart();
    if (removedMsg && res.removed) toast(removedMsg, 'info');
    // Devolve o foco ao mesmo controle depois da re-renderização (acessibilidade).
    if (focusSel) {
      const target = document.querySelector(focusSel);
      if (target && typeof target.focus === 'function') target.focus({ preventScroll: true });
    }
  }

  function initGlobalEvents() {
    document.addEventListener('click', function (ev) {
      const t = ev.target instanceof Element ? ev.target : null;
      if (!t) return;

      const addBtn = t.closest('[data-add]');
      if (addBtn) { ev.preventDefault(); handleAdd(addBtn); return; }

      const cardPlus = t.closest('[data-card-plus]');
      if (cardPlus) {
        const id = cardPlus.getAttribute('data-card-plus');
        handleStepper(id, qtyOf(id) + 1, '[data-card-plus="' + id + '"]', null);
        return;
      }
      const cardMinus = t.closest('[data-card-minus]');
      if (cardMinus) {
        const id = cardMinus.getAttribute('data-card-minus');
        const next = qtyOf(id) - 1;
        if (next <= 0) {
          handleStepper(id, 0, '[data-add="' + id + '"]', null);
          const p = MENU_BY_ID.get(id);
          toast((p ? p.name : 'Item') + ' removido do carrinho.', 'info');
        } else {
          handleStepper(id, next, '[data-card-minus="' + id + '"]', null);
        }
        return;
      }

      const drawerPlus = t.closest('[data-cart-plus]');
      if (drawerPlus) {
        const id = drawerPlus.getAttribute('data-cart-plus');
        handleStepper(id, qtyOf(id) + 1, '[data-cart-plus="' + id + '"]', null);
        return;
      }
      const drawerMinus = t.closest('[data-cart-minus]');
      if (drawerMinus) {
        const id = drawerMinus.getAttribute('data-cart-minus');
        const next = qtyOf(id) - 1;
        if (next <= 0) {
          const p = MENU_BY_ID.get(id);
          handleStepper(id, 0, '[data-add="' + id + '"]', null);
          toast((p ? p.name : 'Item') + ' removido do carrinho.', 'info');
        } else {
          handleStepper(id, next, '[data-cart-minus="' + id + '"]', null);
        }
        return;
      }
      const drawerRemove = t.closest('[data-cart-remove]');
      if (drawerRemove) {
        const id = drawerRemove.getAttribute('data-cart-remove');
        const p = MENU_BY_ID.get(id);
        handleStepper(id, 0, null, (p ? p.name : 'Item') + ' removido do carrinho.');
        return;
      }

      if (t.closest('[data-open-cart]')) { openDrawer(); return; }

      const closeCart = t.closest('[data-close-cart]');
      if (closeCart) {
        closeDrawer();
        if (closeCart.hasAttribute('data-scroll-menu') || closeCart.closest('[data-scroll-menu]')) {
          window.setTimeout(function () {
            const menu = document.getElementById('cardapio');
            if (menu) menu.scrollIntoView({ behavior: 'smooth', block: 'start' });
          }, 280);
        }
        return;
      }

      // Modal Pix
      if (t.closest('[data-pix-close]')) { if (!pixState.redirecting) closePixModal(); return; }
      const copyBtn = t.closest('[data-pix-copy]');
      if (copyBtn) { copyPixCode(copyBtn); return; }
      const checkBtn = t.closest('[data-pix-check]');
      if (checkBtn) {
        if (checkBtn.disabled) return;
        checkBtn.disabled = true;
        checkPixStatus(true).finally(function () {
          window.setTimeout(function () { if (!pixState.paid) checkBtn.disabled = false; }, 500);
        });
        return;
      }
      const renewBtn = t.closest('[data-pix-renew]');
      if (renewBtn) { renewPix(renewBtn); return; }
    });

    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape') {
        if (pixState.open && !pixState.redirecting) { ev.preventDefault(); closePixModal(); return; }
        if (document.body.classList.contains('drawer-open')) { ev.preventDefault(); closeDrawer(); return; }
      }
      if (ev.key === 'Tab' && pixState.open) {
        const modal = $('.pix-modal');
        if (!modal) return;
        const focusables = $$('button:not([disabled]), a[href], textarea, input, select, [tabindex]:not([tabindex="-1"])', modal)
          .filter(function (el) { return !el.hidden && el.offsetParent !== null; });
        if (!focusables.length) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (ev.shiftKey && (document.activeElement === first || document.activeElement === modal)) {
          ev.preventDefault();
          last.focus();
        } else if (!ev.shiftKey && document.activeElement === last) {
          ev.preventDefault();
          first.focus();
        }
      }
    });

    window.addEventListener('storage', function (ev) {
      if (ev.key !== CART_KEY) return;
      cart = readCart();
      renderCart();
      if (pixState.open && !pixState.paid) {
        // O carrinho mudou em outra aba durante o Pix: não interrompe o pagamento em andamento.
      }
    });

    window.addEventListener('pageshow', function () {
      // Ao voltar pelo histórico (bfcache), re-sincroniza botões e resumo.
      payState.busy = false;
      restorePayButtons();
      renderCart();
    });
  }

  /* ======================================================================
     INICIALIZAÇÃO
     ====================================================================== */
  function init() {
    initFilters();
    initGlobalEvents();
    initCheckout();
    initPixModal();
    initSuccessCleanup();
    initSuccessPending();
    initTrackPage();
    renderCart();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
