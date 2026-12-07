(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const faDigits = (s) => String(s).replace(/\d/g, (d) => '۰۱۲۳۴۵۶۷۸۹'[d]);
  const fmt = (n) => faDigits(Number(n || 0).toLocaleString('en-US')).replace(/,/g, '٬');

  function toast(msg, kind = 'info') {
    let box = $('.toasts');
    if (!box) { box = document.createElement('div'); box.className = 'toasts'; document.body.appendChild(box); }
    const t = document.createElement('div');
    t.className = 'toast ' + kind; t.textContent = msg; box.appendChild(t);
    setTimeout(() => { t.classList.add('hide'); setTimeout(() => t.remove(), 450); }, 3500);
  }

  // flash toasts fade out
  $$('.toast').forEach((t) => setTimeout(() => { t.classList.add('hide'); setTimeout(() => t.remove(), 450); }, 6000));

  // mobile menu
  const burger = $('[data-burger]'), links = $('[data-links]');
  if (burger) burger.addEventListener('click', () => {
    const open = links.classList.toggle('open');
    burger.setAttribute('aria-expanded', open);
  });

  // scroll reveal
  const rv = $$('.reveal');
  if ('IntersectionObserver' in window && !reduce) {
    const io = new IntersectionObserver((es) => es.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); }
    }), { threshold: 0.12 });
    rv.forEach((el, i) => { el.style.transitionDelay = (i % 4) * 70 + 'ms'; io.observe(el); });
  } else rv.forEach((el) => el.classList.add('in'));

  // typed code in hero
  const code = $('[data-typed]');
  if (code) {
    const parts = [
      ['k', 'public final class '], ['t', 'BinGoPlugin '], ['k', 'extends '], ['t', 'JavaPlugin '], ['', '{\n\n    '],
      ['f', '@Override\n    '], ['k', 'public void '], ['f', 'onEnable'], ['', '() {\n        '],
      ['c', '// your idea, running on your server\n        '],
      ['f', 'getLogger'], ['', '().'], ['f', 'info'], ['', '('], ['s', '"BinGo is ready!"'], ['', ');\n        '],
      ['f', 'registerCommands'], ['', '();\n    }\n}'],
    ];
    const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');
    const render = (pi, ci) => {
      let h = '';
      parts.forEach(([c, t], i) => {
        if (i < pi) h += c ? `<span class="${c}">${esc(t)}</span>` : esc(t);
        else if (i === pi) { const s = esc(t.slice(0, ci)); h += c ? `<span class="${c}">${s}</span>` : s; }
      });
      code.innerHTML = h + '<span class="caret"></span>';
    };
    if (reduce) { render(parts.length, 0); code.querySelector('.caret').remove(); }
    else {
      let pi = 0, ci = 0;
      const tick = () => {
        render(pi, ci);
        if (++ci > parts[pi][1].length) { pi++; ci = 0; }
        if (pi >= parts.length) return; // finished, caret keeps blinking
        setTimeout(tick, 28 + Math.random() * 45);
      };
      setTimeout(tick, 500);
    }
  }

  // password show/hide
  $$('[data-toggle-pass]').forEach((b) => b.addEventListener('click', () => {
    const i = b.parentElement.querySelector('input');
    const show = i.type === 'password';
    i.type = show ? 'text' : 'password';
    b.textContent = show ? 'پنهان' : 'نمایش';
  }));

  // password strength
  const pw = $('[data-strength]');
  if (pw) {
    const meter = $('[data-meter]'), rules = $$('[data-rules] li');
    const tests = {
      len: (v) => v.length >= 8, lower: (v) => /[a-z]/.test(v), upper: (v) => /[A-Z]/.test(v),
      digit: (v) => /\d/.test(v), symbol: (v) => /[^A-Za-z0-9]/.test(v),
    };
    pw.addEventListener('input', () => {
      let n = 0;
      rules.forEach((li) => { const ok = tests[li.dataset.rule](pw.value); li.classList.toggle('ok', ok); if (ok) n++; });
      if (pw.value.length >= 12 && n === 5) n = 6;
      meter.style.width = (n / 6 * 100) + '%';
      meter.style.background = n <= 2 ? 'var(--bad)' : n <= 4 ? 'var(--amber)' : 'var(--ok)';
    });
  }

  // avatar preview
  const av = $('[data-avatar]');
  if (av) av.addEventListener('change', () => {
    const f = av.files[0], img = $('[data-avatar-img]'), ph = $('[data-avatar-ph]');
    if (!f) { img.hidden = true; ph.hidden = false; return; }
    if (f.size > 2 * 1024 * 1024) { toast('حجم عکس بیشتر از ۲ مگابایت است.', 'error'); av.value = ''; return; }
    img.src = URL.createObjectURL(f); img.hidden = false; ph.hidden = true;
  });

  // file label
  $$('[data-file]').forEach((inp) => {
    const lbl = inp.parentElement.querySelector('[data-file-label]'), orig = lbl.textContent;
    inp.addEventListener('change', () => {
      const f = inp.files[0];
      lbl.textContent = f ? `${f.name} (${(f.size / 1048576).toFixed(1)} MB)` : orig;
    });
  });

  // budget slider <-> number
  const bud = $('[data-budget]');
  if (bud) {
    const min = +bud.dataset.min, max = +bud.dataset.max;
    const range = $('[data-range]', bud), num = $('[data-num]', bud), out = $('[data-out]', bud);
    const show = () => { out.textContent = fmt(num.value) + ' تومان'; };
    range.addEventListener('input', () => { num.value = range.value; show(); });
    num.addEventListener('input', () => { const v = Math.min(max, Math.max(min, +num.value || min)); range.value = v; show(); });
    show();
  }

  // bot token box
  const box = $('[data-token-box]');
  if (box) {
    const tok = $('input', box), radios = $$('[data-run]');
    const sync = () => {
      const yes = radios.some((r) => r.checked && r.value === 'yes');
      box.hidden = !yes; tok.required = yes;
    };
    radios.forEach((r) => r.addEventListener('change', sync)); sync();
  }

  // discord: copy handle then open
  $$('[data-copy]').forEach((a) => a.addEventListener('click', () => {
    if (navigator.clipboard) navigator.clipboard.writeText(a.dataset.copy).then(() => toast('آیدی دیسکورد کپی شد: ' + a.dataset.copy, 'success'), () => {});
  }));

  // prevent double submit
  $$('form[data-once]').forEach((f) => f.addEventListener('submit', () => {
    const b = f.querySelector('button[type=submit]');
    if (b) setTimeout(() => { b.disabled = true; b.textContent = 'در حال ارسال...'; }, 0);
  }));
})();
