/* ReClaim admin dashboard charts (Chart.js, real Firestore data passed as window.RC_CHARTS) */
(function () {
  if (!window.Chart || !window.RC_CHARTS) {
    document.querySelectorAll('.rc-skel').forEach(function (el) { el.classList.remove('rc-skel'); });
    return;
  }
  var C = window.RC_CHARTS;
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var anim = reduce ? false : { duration: 550, easing: 'easeOutQuart' };
  Chart.defaults.font = { family: 'Poppins, Arial, sans-serif', size: 11 };
  Chart.defaults.color = '#6E7E80';

  var tip = {
    backgroundColor: '#103F43', titleColor: '#fff', bodyColor: '#E5EBE8',
    padding: 8, cornerRadius: 6, boxPadding: 4, displayColors: true
  };
  function ready(id) {
    var s = document.getElementById(id);
    if (s) s.classList.remove('rc-skel');
  }

  // Platform activity line chart (last 14 days)
  var ac = document.getElementById('chartActivity');
  if (ac) {
    var ctx = ac.getContext('2d');
    var g = ctx.createLinearGradient(0, 0, 0, 200);
    g.addColorStop(0, 'rgba(20,87,92,.16)');
    g.addColorStop(1, 'rgba(20,87,92,0)');
    function ds(label, data, color, fill) {
      return { label: label, data: data, borderColor: color, backgroundColor: fill || color,
        borderWidth: 2, tension: 0.35, pointRadius: 2.5, pointHoverRadius: 5,
        pointBackgroundColor: '#fff', pointBorderColor: color, pointBorderWidth: 1.75, fill: !!fill };
    }
    new Chart(ac, {
      type: 'line',
      data: { labels: C.activity.labels, datasets: [
        ds('Reports', C.activity.series.reports, '#14575C', g),
        ds('Claims', C.activity.series.claims, '#F2A71B'),
        ds('Signups', C.activity.series.signups, '#5FA8AD') ] },
      options: { maintainAspectRatio: false, animation: anim,
        interaction: { mode: 'index', intersect: false },
        scales: {
          x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 7 } },
          y: { beginAtZero: true, ticks: { precision: 0, stepSize: 1 }, grid: { color: '#EEF2F0' }, border: { display: false } } },
        plugins: { legend: { position: 'top', align: 'end', labels: { usePointStyle: true, pointStyle: 'circle', boxWidth: 7, padding: 12 } }, tooltip: tip } }
    });
    ready('skelActivity');
  }
})();
