/*
 * Progressive enhancement for the pay page. Without this script the page
 * still shows everything and reloads itself every 30 seconds.
 */
(function () {
    'use strict';
    var root = document.documentElement;
    root.className += ' js';

    // The shop's brand color. Set from script because pretix's content
    // security policy does not allow inline styles; without JavaScript the
    // default from pay.css is used.
    var accent = root.getAttribute('data-accent');
    if (/^#[0-9a-f]{6}$/i.test(accent || '')) {
        root.style.setProperty('--np-accent', accent);
        root.style.setProperty('--np-on-accent', root.getAttribute('data-on-accent') || '#fff');
    }

    // Everything below needs the document.
    document.addEventListener('DOMContentLoaded', function () {

    // Copy buttons: the whole row is the target, and the button itself
    // says what happened, without changing size.
    Array.prototype.forEach.call(document.querySelectorAll('.copyrow[data-copy]'), function (row) {
        var button = row.querySelector('button');
        var timer;
        row.addEventListener('click', function (e) {
            // don't hijack a manual text selection
            var sel = window.getSelection();
            if (!button.contains(e.target) && sel && sel.toString() && row.contains(sel.anchorNode)) return;
            var text = document.getElementById(row.getAttribute('data-copy')).textContent.trim();
            navigator.clipboard.writeText(text).then(function () {
                // pay.css swaps the button's two labels in place
                row.classList.add('copied');
                clearTimeout(timer);
                timer = setTimeout(function () { row.classList.remove('copied'); }, 2000);
            });
        });
    });

    var statusEl = document.getElementById('status-text');
    if (!statusEl) return;
    var detailEl = document.getElementById('status-detail');
    var checkEl = document.getElementById('status-check');
    var textsEl = document.getElementById('status-texts');
    var texts = textsEl ? JSON.parse(textsEl.textContent) : {};
    var statusUrl = statusEl.getAttribute('data-status-url');
    var step = parseInt(document.querySelector('.progress').getAttribute('data-step'), 10);

    function setStatus(s) {
        var t = texts[s] || [s, ''];
        statusEl.textContent = t[0];
        detailEl.textContent = t[1];
        statusEl.setAttribute('data-status', s);
    }

    // Countdown until the quoted price is refreshed. The server sends
    // seconds-remaining (no client clock comparison); performance.now()
    // is monotonic, so the countdown is immune to clock skew/changes.
    var rateEl = document.getElementById('rate-count');
    var rateDeadline = null;
    function syncRateCountdown(seconds) {
        rateDeadline = (seconds === null || isNaN(seconds))
            ? null : performance.now() + seconds * 1000;
    }
    if (rateEl) {
        syncRateCountdown(parseInt(rateEl.getAttribute('data-remaining'), 10));
        setInterval(function () {
            if (rateDeadline === null) return;
            var left = Math.floor((rateDeadline - performance.now()) / 1000);
            if (left <= 0) {
                rateEl.textContent = '…';
                return;
            }
            var m = Math.floor(left / 60), s = left % 60;
            rateEl.textContent = m + ':' + (s < 10 ? '0' : '') + s;
        }, 1000);
    }

    function showPaid(url) {
        // Let the success register before the page changes under the
        // customer; it is the moment they were waiting for.
        var paid = document.getElementById('paid');
        if (!paid) { window.location = url; return; }
        paid.hidden = false;
        setTimeout(function () { window.location = url; }, 1600);
    }

    var amountEl = document.getElementById('amount');
    function poll() {
        fetch(statusUrl, {headers: {'Accept': 'application/json'}})
            .then(function (r) { return r.json(); })
            .then(function (data) {
                // visible proof that the page is alive and checking
                checkEl.classList.remove('offline');
                checkEl.textContent = checkEl.getAttribute('data-label') + ' ' +
                    new Date().toLocaleTimeString();

                if (data.redirect) {
                    if (data.paid) showPaid(data.redirect);
                    else window.location = data.redirect;
                    return;
                }
                var stale =
                    // the payment moved on: swap "send" for "we have it"
                    data.step !== step ||
                    data.quota_exceeded ||
                    (data.status === 'partially_paid' && !document.getElementById('partial-notice')) ||
                    // the price was refreshed server-side: amount and QR
                    // codes must all change together
                    (data.pay_amount && amountEl &&
                        data.pay_amount !== amountEl.getAttribute('data-quoted'));
                if (stale) {
                    window.location.reload();
                    return;
                }
                setStatus(data.status);
                if (rateEl) {
                    syncRateCountdown(data.rate_remaining === null ? null : data.rate_remaining);
                    rateEl.parentNode.style.display =
                        (data.rate_remaining === null) ? 'none' : '';
                }
                setTimeout(poll, 5000);
            })
            .catch(function () {
                checkEl.classList.add('offline');
                checkEl.textContent = checkEl.getAttribute('data-offline');
                setTimeout(poll, 10000);
            });
    }
    if (statusUrl) {
        setTimeout(poll, 5000);
    }

    });
})();
