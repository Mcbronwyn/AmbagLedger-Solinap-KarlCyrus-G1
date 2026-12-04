/* ==========================================================================
   AmbagLedger Vanilla JS Interactions
   Dependency-free progressive enhancements served via WhiteNoise
   ========================================================================== */

(function () {
    'use strict';

    document.addEventListener('DOMContentLoaded', function () {
        initSidebar();
        initDismissibleAlerts();
        initCopyInviteCodes();
        initPasswordToggles();
        initTableSearch();
        initReceiptPreview();
        initReceiptModal();
        initOverflowMenus();
        initSegmentedTabs();
        initNavigationProgress();
    });

    /* 1. Sidebar Collapse & Mobile Drawer
       ---------------------------------------------------------------------- */
    function initSidebar() {
        var toggleBtn = document.getElementById('sidebarToggleBtn');
        var mobileBtn = document.getElementById('mobileMenuBtn');
        var backdrop = document.getElementById('sidebarBackdrop');

        function closeMobileDrawer() {
            document.body.classList.remove('sidebar-mobile-open');
        }

        if (toggleBtn) {
            toggleBtn.addEventListener('click', function () {
                if (window.innerWidth <= 768) {
                    document.body.classList.toggle('sidebar-mobile-open');
                } else {
                    var collapsed = document.body.classList.toggle('sidebar-collapsed');
                    try {
                        localStorage.setItem('ambag_sidebar_collapsed', collapsed ? '1' : '0');
                    } catch (e) {
                        // Ignore storage restrictions
                    }
                }
            });
        }

        if (mobileBtn) {
            mobileBtn.addEventListener('click', function () {
                document.body.classList.add('sidebar-mobile-open');
            });
        }

        if (backdrop) {
            backdrop.addEventListener('click', closeMobileDrawer);
        }

        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && document.body.classList.contains('sidebar-mobile-open')) {
                closeMobileDrawer();
            }
        });
    }

    /* 2. Dismissible Flash Alerts
       ---------------------------------------------------------------------- */
    function initDismissibleAlerts() {
        document.addEventListener('click', function (e) {
            var closeBtn = e.target.closest('[data-alert-dismiss]');
            if (!closeBtn) return;

            var alertEl = closeBtn.closest('.alert');
            if (!alertEl) return;

            alertEl.classList.add('is-dismissing');
            window.setTimeout(function () {
                if (alertEl.parentNode) {
                    alertEl.parentNode.removeChild(alertEl);
                }
            }, 180);
        });
    }

    /* 3. One-Click Invite Code Copy
       ---------------------------------------------------------------------- */
    function copyTextFallback(text) {
        var textarea = document.createElement('textarea');
        textarea.value = text;
        textarea.setAttribute('readonly', '');
        textarea.style.position = 'fixed';
        textarea.style.opacity = '0';
        document.body.appendChild(textarea);
        textarea.select();
        try {
            document.execCommand('copy');
        } catch (err) {
            // Fallback failed silently
        }
        document.body.removeChild(textarea);
    }

    function initCopyInviteCodes() {
        document.addEventListener('click', function (e) {
            var btn = e.target.closest('[data-copy-code]');
            if (!btn) return;

            var code = btn.getAttribute('data-copy-code');
            if (!code) return;

            var labelEl = btn.querySelector('[data-copy-label]') || btn;
            var originalLabel = btn.getAttribute('data-original-label') || labelEl.textContent;
            btn.setAttribute('data-original-label', originalLabel);

            var markCopied = function () {
                btn.classList.add('is-copied');
                labelEl.textContent = 'Copied';
                if (btn._copyTimer) {
                    window.clearTimeout(btn._copyTimer);
                }
                btn._copyTimer = window.setTimeout(function () {
                    btn.classList.remove('is-copied');
                    labelEl.textContent = originalLabel;
                }, 1800);
            };

            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(code).then(markCopied, function () {
                    copyTextFallback(code);
                    markCopied();
                });
            } else {
                copyTextFallback(code);
                markCopied();
            }
        });
    }

    /* 4. Show / Hide Password Toggle
       ---------------------------------------------------------------------- */
    function initPasswordToggles() {
        document.addEventListener('click', function (e) {
            var toggle = e.target.closest('[data-password-toggle]');
            if (!toggle) return;

            var wrap = toggle.closest('.password-field-wrap');
            if (!wrap) return;

            var input = wrap.querySelector('input');
            if (!input) return;

            var isPassword = input.type === 'password';
            input.type = isPassword ? 'text' : 'password';
            toggle.setAttribute('aria-pressed', isPassword ? 'true' : 'false');
            toggle.textContent = isPassword ? 'Hide' : 'Show';
        });
    }

    /* 5. Client-Side Roster / Table Search
       ---------------------------------------------------------------------- */
    function initTableSearch() {
        var inputs = document.querySelectorAll('[data-table-search]');
        inputs.forEach(function (input) {
            var targetId = input.getAttribute('data-table-search');
            var table = document.getElementById(targetId);
            if (!table) return;

            var tbody = table.querySelector('tbody');
            if (!tbody) return;

            input.addEventListener('input', function () {
                var query = input.value.trim().toLowerCase();
                var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr:not([data-empty-search-row])'));
                var visibleCount = 0;

                rows.forEach(function (row) {
                    var text = row.textContent.toLowerCase();
                    var matches = !query || text.indexOf(query) !== -1;
                    row.style.display = matches ? '' : 'none';
                    if (matches) visibleCount += 1;
                });

                var emptyRow = tbody.querySelector('[data-empty-search-row]');
                if (visibleCount === 0 && rows.length > 0) {
                    if (!emptyRow) {
                        var colCount = table.querySelectorAll('thead th').length || 1;
                        emptyRow = document.createElement('tr');
                        emptyRow.setAttribute('data-empty-search-row', '1');
                        var td = document.createElement('td');
                        td.colSpan = colCount;
                        td.className = 'table-empty-search';
                        td.textContent = 'No matching records found.';
                        emptyRow.appendChild(td);
                        tbody.appendChild(emptyRow);
                    }
                    emptyRow.style.display = '';
                } else if (emptyRow) {
                    emptyRow.style.display = 'none';
                }
            });
        });
    }

    /* 6. Client-Side Receipt Upload Preview
       ---------------------------------------------------------------------- */
    function initReceiptPreview() {
        var previewBox = document.querySelector('[data-receipt-preview]');
        if (!previewBox) return;

        var form = previewBox.closest('form');
        if (!form) return;

        var fileInput = form.querySelector('input[type="file"]');
        if (!fileInput) return;

        var thumb = previewBox.querySelector('[data-receipt-thumb]');
        var nameEl = previewBox.querySelector('[data-receipt-name]');
        var infoEl = previewBox.querySelector('[data-receipt-info]');
        var errEl = previewBox.querySelector('[data-receipt-error]');
        var activeObjectUrl = null;

        fileInput.addEventListener('change', function () {
            if (activeObjectUrl) {
                URL.revokeObjectURL(activeObjectUrl);
                activeObjectUrl = null;
            }

            var file = fileInput.files && fileInput.files[0];
            if (!file) {
                previewBox.classList.remove('has-preview');
                return;
            }

            var validTypes = ['image/png', 'image/jpeg'];
            var sizeKb = Math.max(1, Math.round(file.size / 1024));
            var sizeText = sizeKb >= 1024 ? (file.size / (1024 * 1024)).toFixed(2) + ' MB' : sizeKb + ' KB';

            previewBox.classList.add('has-preview');
            if (nameEl) nameEl.textContent = file.name;

            if (validTypes.indexOf(file.type) === -1) {
                if (thumb) thumb.style.display = 'none';
                if (infoEl) infoEl.textContent = sizeText;
                if (errEl) {
                    errEl.textContent = 'Only PNG and JPEG receipt images are supported.';
                    errEl.style.display = 'block';
                }
                return;
            }

            if (errEl) {
                errEl.textContent = '';
                errEl.style.display = 'none';
            }
            if (infoEl) infoEl.textContent = file.type.replace('image/', '').toUpperCase() + ' · ' + sizeText;

            if (thumb) {
                activeObjectUrl = URL.createObjectURL(file);
                thumb.src = activeObjectUrl;
                thumb.style.display = 'block';
            }
        });
    }

    /* 7. Enhanced Receipt Inspector Modal (Loading, Zoom, Focus Trap & Restore)
       ---------------------------------------------------------------------- */
    function initReceiptModal() {
        var modal = document.getElementById('receiptModal');
        if (!modal) return;

        var modalBody = document.getElementById('receiptModalBody');
        var modalImg = document.getElementById('receiptModalImg');
        var modalTitle = document.getElementById('receiptModalTitle');
        var modalMeta = document.getElementById('receiptModalMeta');
        var modalLink = document.getElementById('receiptModalOpenTab');
        var zoomBtn = document.getElementById('receiptModalZoom');
        var closeBtn = document.getElementById('receiptModalClose');
        var lastTrigger = null;

        function resetZoom() {
            if (modalImg) modalImg.classList.remove('is-zoomed');
            if (zoomBtn) {
                zoomBtn.textContent = 'Zoom In';
                zoomBtn.setAttribute('aria-pressed', 'false');
            }
        }

        function toggleZoom() {
            if (!modalImg || !modalImg.src) return;
            var zoomed = modalImg.classList.toggle('is-zoomed');
            if (zoomBtn) {
                zoomBtn.textContent = zoomed ? 'Reset Zoom' : 'Zoom In';
                zoomBtn.setAttribute('aria-pressed', zoomed ? 'true' : 'false');
            }
        }

        function closeReceiptModal() {
            if (!modal.classList.contains('open')) return;
            modal.classList.remove('open');
            resetZoom();
            if (modalBody) modalBody.classList.remove('is-loading');
            if (modalImg) modalImg.removeAttribute('src');
            if (lastTrigger && typeof lastTrigger.focus === 'function') {
                lastTrigger.focus();
            }
            lastTrigger = null;
        }

        if (modalImg) {
            modalImg.addEventListener('load', function () {
                if (modalBody) modalBody.classList.remove('is-loading');
            });
            modalImg.addEventListener('error', function () {
                if (modalBody) modalBody.classList.remove('is-loading');
            });
            modalImg.addEventListener('click', toggleZoom);
        }

        if (zoomBtn) {
            zoomBtn.addEventListener('click', toggleZoom);
        }

        document.addEventListener('click', function (e) {
            var trigger = e.target.closest('[data-receipt-url]');
            if (!trigger) return;

            e.preventDefault();
            lastTrigger = trigger;

            var url = trigger.getAttribute('data-receipt-url');
            if (modalTitle) modalTitle.textContent = trigger.getAttribute('data-receipt-title') || 'Receipt Proof';
            if (modalMeta) modalMeta.textContent = trigger.getAttribute('data-receipt-meta') || '';
            if (modalLink) modalLink.href = url;

            resetZoom();
            if (modalBody) modalBody.classList.add('is-loading');
            modal.classList.add('open');
            if (modalImg) modalImg.src = url;

            if (closeBtn) {
                window.setTimeout(function () {
                    closeBtn.focus();
                }, 40);
            }
        });

        if (closeBtn) {
            closeBtn.addEventListener('click', closeReceiptModal);
        }

        modal.addEventListener('click', function (e) {
            if (e.target === modal) closeReceiptModal();
        });

        document.addEventListener('keydown', function (e) {
            if (!modal.classList.contains('open')) return;

            if (e.key === 'Escape') {
                closeReceiptModal();
                return;
            }

            if (e.key === 'Tab') {
                var focusables = Array.prototype.slice.call(
                    modal.querySelectorAll('a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])')
                );
                if (!focusables.length) return;
                var first = focusables[0];
                var last = focusables[focusables.length - 1];
                if (e.shiftKey && document.activeElement === first) {
                    e.preventDefault();
                    last.focus();
                } else if (!e.shiftKey && document.activeElement === last) {
                    e.preventDefault();
                    first.focus();
                }
            }
        });
    }

    /* 8. Overflow Menus (Close on Outside Click, Escape, or Sibling Open)
       ---------------------------------------------------------------------- */
    function initOverflowMenus() {
        document.addEventListener('click', function (e) {
            var clickedMenu = e.target.closest('.overflow-menu');
            document.querySelectorAll('.overflow-menu[open]').forEach(function (menu) {
                if (menu !== clickedMenu) {
                    menu.removeAttribute('open');
                }
            });
        });

        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape') {
                document.querySelectorAll('.overflow-menu[open]').forEach(function (menu) {
                    menu.removeAttribute('open');
                });
            }
        });
    }

    /* 9. Apple Segmented Tabs (Accessible Tab Switching)
       ---------------------------------------------------------------------- */
    function initSegmentedTabs() {
        var tabGroups = document.querySelectorAll('[data-tabs]');
        tabGroups.forEach(function (group) {
            var tabs = Array.prototype.slice.call(group.querySelectorAll('[data-tab-target]'));
            var panels = Array.prototype.slice.call(group.querySelectorAll('[data-tab-panel]'));
            if (!tabs.length || !panels.length) return;

            function activate(targetName) {
                tabs.forEach(function (tab) {
                    var isActive = tab.getAttribute('data-tab-target') === targetName;
                    tab.classList.toggle('is-active', isActive);
                    tab.setAttribute('aria-selected', isActive ? 'true' : 'false');
                    tab.setAttribute('tabindex', isActive ? '0' : '-1');
                });
                panels.forEach(function (panel) {
                    var isMatch = panel.getAttribute('data-tab-panel') === targetName;
                    panel.hidden = !isMatch;
                });
            }

            tabs.forEach(function (tab, idx) {
                tab.addEventListener('click', function () {
                    activate(tab.getAttribute('data-tab-target'));
                });
                tab.addEventListener('keydown', function (e) {
                    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
                        e.preventDefault();
                        var dir = e.key === 'ArrowRight' ? 1 : -1;
                        var next = tabs[(idx + dir + tabs.length) % tabs.length];
                        activate(next.getAttribute('data-tab-target'));
                        next.focus();
                    }
                });
            });
        });
    }

    /* 10. Top Navigation Progress Indicator
       ---------------------------------------------------------------------- */
    function initNavigationProgress() {
        var bar = null;
        var showTimer = null;

        function ensureBar() {
            if (!bar) {
                bar = document.createElement('div');
                bar.className = 'nav-progress-bar';
                bar.setAttribute('aria-hidden', 'true');
                document.body.appendChild(bar);
            }
            return bar;
        }

        function startProgress() {
            if (showTimer) {
                window.clearTimeout(showTimer);
            }
            // Delay 120ms so near-instant transitions never flash the bar
            showTimer = window.setTimeout(function () {
                var el = ensureBar();
                el.classList.remove('is-complete');
                el.classList.add('is-active');
            }, 120);
        }

        function resetProgress() {
            if (showTimer) {
                window.clearTimeout(showTimer);
                showTimer = null;
            }
            if (bar) {
                bar.classList.remove('is-active', 'is-complete');
            }
        }

        document.addEventListener('click', function (e) {
            if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
                return;
            }
            var link = e.target.closest('a[href]');
            if (!link) return;
            if (link.hasAttribute('download') || link.hasAttribute('data-receipt-url')) return;
            var target = link.getAttribute('target');
            if (target && target !== '_self') return;

            var href = link.getAttribute('href');
            if (!href || href.charAt(0) === '#' || href.indexOf('javascript:') === 0) return;

            var dest;
            try {
                dest = new URL(link.href, window.location.href);
            } catch (err) {
                return;
            }
            if (dest.origin !== window.location.origin) return;
            if (dest.pathname === window.location.pathname && dest.search === window.location.search && dest.hash) {
                return;
            }
            // Skip CSV / file download endpoints
            if (dest.pathname.indexOf('/export/') !== -1) return;

            startProgress();
        });

        document.addEventListener('submit', function (e) {
            if (e.defaultPrevented) return;
            var form = e.target;
            if (!form || (form.getAttribute('target') && form.getAttribute('target') !== '_self')) return;
            startProgress();
        });

        window.addEventListener('pageshow', resetProgress);
    }
})();
