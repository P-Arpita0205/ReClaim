/* =============================================================
   ReClaim UI Interactions (plain JavaScript, no animation libs)
   ============================================================= */

// 1) Toast auto-dismiss (errors stay open until user closes them)
function dismissToast(el) {
  if (!el || el.classList.contains('rc-toast-leaving')) return;
  el.classList.add('rc-toast-leaving');
  setTimeout(() => el.remove(), 220);
}

document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.rc-toast[data-autoclose="true"]').forEach((toast) => {
    setTimeout(() => dismissToast(toast), 4500);
  });

  // 2) Submit spinner + disable button while POST forms submit
  document.querySelectorAll('form[method="post"], form[method="POST"]').forEach((form) => {
    form.addEventListener('submit', () => {
      const btn = form.querySelector('button[type="submit"], button:not([type])');
      if (!btn || btn.disabled) return;
      btn.disabled = true;
      const label = btn.dataset.loadingText || 'Please wait...';
      btn.innerHTML = `<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>${label}`;
    });
  });

  // 3) Animate progress tracker & AI match score bars from 0 to target width
  requestAnimationFrame(() => {
    document.querySelectorAll('[data-target-width]').forEach((el) => {
      el.style.width = el.dataset.targetWidth;
    });
  });

  // 4) Viewport reveal for "How It Works" steps (respects reduced motion)
  const reveals = document.querySelectorAll('.rc-reveal');
  if (reveals.length) {
    if ('IntersectionObserver' in window && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      const obs = new IntersectionObserver((entries) => {
        entries.forEach((e) => {
          if (e.isIntersecting) {
            e.target.classList.add('is-visible');
            obs.unobserve(e.target);
          }
        });
      }, { threshold: 0.15 });
      reveals.forEach((el) => obs.observe(el));
    } else {
      reveals.forEach((el) => el.classList.add('is-visible'));
    }
  }

  // 5) Quick client-side search filter for admin tables
  document.querySelectorAll('[data-table-search]').forEach((input) => {
    const table = document.querySelector(input.dataset.tableSearch);
    if (!table) return;
    input.addEventListener('input', () => {
      const q = input.value.trim().toLowerCase();
      table.querySelectorAll('tbody tr').forEach((row) => {
        row.style.display = row.textContent.toLowerCase().includes(q) ? '' : 'none';
      });
    });
  });
});
