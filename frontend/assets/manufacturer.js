/**
 * FoodSure 360 — Manufacturer Portal Controller
 * 
 * Manages:
 * - Subnav tabs (Overview, Products, Batches, QR Generator, Preview)
 * - Live stats from GET /api/v1/registry/stats
 * - Product registration (POST /api/v1/registry/products)
 * - Batch management (POST /api/v1/registry/batches)
 * - QR code rendering, download, and print
 * - Live consumer verification preview
 */

(function () {
  'use strict';

  // Subnav Buttons & Sections
  const tabs = {
    overview: { btn: document.getElementById('tabBtnOverview'), sec: document.getElementById('secOverview') },
    products: { btn: document.getElementById('tabBtnProducts'), sec: document.getElementById('secProducts') },
    batches: { btn: document.getElementById('tabBtnBatches'), sec: document.getElementById('secBatches') },
    qr: { btn: document.getElementById('tabBtnQr'), sec: document.getElementById('secQr') },
    preview: { btn: document.getElementById('tabBtnPreview'), sec: document.getElementById('secPreview') },
  };

  function switchTab(tabKey) {
    Object.keys(tabs).forEach((key) => {
      const item = tabs[key];
      if (key === tabKey) {
        item.btn.classList.add('active');
        item.sec.style.display = 'block';
      } else {
        item.btn.classList.remove('active');
        item.sec.style.display = 'none';
      }
    });

    if (tabKey === 'overview') loadOverviewData();
    if (tabKey === 'batches') loadBatchesSection();
    if (tabKey === 'qr') populateQrSelector();
    if (tabKey === 'preview') populatePreviewSelector();
  }

  Object.keys(tabs).forEach((key) => {
    tabs[key].btn.addEventListener('click', () => switchTab(key));
  });

  // Overview Quick Actions
  document.getElementById('btnQuickNewProduct').addEventListener('click', () => switchTab('products'));
  document.getElementById('btnQuickNewBatch').addEventListener('click', () => switchTab('batches'));
  document.getElementById('btnViewAllProducts').addEventListener('click', () => switchTab('products'));
  document.getElementById('btnViewAllBatches').addEventListener('click', () => switchTab('batches'));

  // =========================================================================
  // OVERVIEW DATA LOADER
  // =========================================================================

  async function loadOverviewData() {
    const apiBase = typeof getApiBase === 'function' ? getApiBase() : '';
    
    // 1. Fetch live stats
    try {
      const statsRes = await fetch(`${apiBase}/api/v1/registry/stats`);
      if (statsRes.ok) {
        const stats = await statsRes.json();
        document.getElementById('statProducts').textContent = stats.total_products;
        document.getElementById('statBatches').textContent = stats.total_batches;
        document.getElementById('statQrCodes').textContent = stats.total_qr_codes;
        document.getElementById('statIncomplete').textContent = stats.incomplete_batches;
      }
    } catch (e) {
      console.warn('Failed to fetch stats:', e);
    }

    // 2. Fetch products for overview
    try {
      const prodRes = await fetch(`${apiBase}/api/v1/registry/products`);
      if (prodRes.ok) {
        const products = await prodRes.json();
        const pList = document.getElementById('overviewProductsList');
        pList.innerHTML = '';
        if (products.length === 0) {
          pList.innerHTML = '<div style="font-size:0.8rem;color:var(--text-muted);">No products registered yet.</div>';
        } else {
          products.slice(-5).reverse().forEach((p) => {
            const row = document.createElement('div');
            row.style.cssText = 'display:flex;justify-content:space-between;align-items:center;padding:0.65rem 0.85rem;background:var(--bg-subtle);border-radius:var(--radius-sm);border:1px solid var(--border-light);font-size:0.825rem;';
            row.innerHTML = `
              <div>
                <strong style="color:var(--text-primary);">${p.name}</strong>
                <div style="font-size:0.725rem;color:var(--text-muted);">${p.brand} • <code style="color:var(--primary);">${p.product_id}</code></div>
              </div>
              <span class="tag-pill" style="font-size:0.65rem;background:white;">${p.category}</span>
            `;
            pList.appendChild(row);
          });
        }
      }
    } catch (e) {
      console.warn('Failed to fetch products for overview:', e);
    }

    // 3. Fetch batches for overview
    try {
      const clientOrigin = window.location.origin;
      const batchRes = await fetch(`${apiBase}/api/v1/registry/batches?base_url=${encodeURIComponent(clientOrigin)}`);
      if (batchRes.ok) {
        const batches = await batchRes.json();
        const bList = document.getElementById('overviewBatchesList');
        bList.innerHTML = '';
        if (batches.length === 0) {
          bList.innerHTML = '<div style="font-size:0.8rem;color:var(--text-muted);">No batches created yet.</div>';
        } else {
          batches.slice(-5).reverse().forEach((b) => {
            const row = document.createElement('div');
            row.style.cssText = 'display:flex;justify-content:space-between;align-items:center;padding:0.65rem 0.85rem;background:var(--bg-subtle);border-radius:var(--radius-sm);border:1px solid var(--border-light);font-size:0.825rem;';
            row.innerHTML = `
              <div>
                <strong style="color:var(--text-primary);">Batch #${b.batch_number}</strong>
                <div style="font-size:0.725rem;color:var(--text-muted);">${b.product_name || 'Commodity'} • Token: <code style="color:var(--primary);">${b.qr_identifier}</code></div>
              </div>
              <button class="btn-pill btn-pill-secondary" style="font-size:0.7rem;padding:0.25rem 0.65rem;" onclick="window.viewQrForBatch('${b.batch_id}')">
                🔲 View QR
              </button>
            `;
            bList.appendChild(row);
          });
        }
      }
    } catch (e) {
      console.warn('Failed to fetch batches for overview:', e);
    }
  }

  // =========================================================================
  // PRODUCT REGISTRATION
  // =========================================================================

  const formRegisterProduct = document.getElementById('formRegisterProduct');
  const prodSuccessBox = document.getElementById('prodSuccessBox');
  const prodSuccessSummary = document.getElementById('prodSuccessSummary');
  const prodSuccessId = document.getElementById('prodSuccessId');
  let lastRegisteredProductId = null;

  document.getElementById('btnPrefillDemoProd').addEventListener('click', () => {
    document.getElementById('prodName').value = 'FarmFresh Pure Desi Cow Ghee 500ml';
    document.getElementById('prodBrand').value = 'VedicDairy';
    document.getElementById('prodCategory').value = 'DAIRY';
    document.getElementById('prodManufacturer').value = 'Vedic Dairy & Agro Foods Ltd., Anand, Gujarat';
    document.getElementById('prodIngredients').value = '100% Pure Clarified Butterfat (Milk Fat)';
    document.getElementById('prodAllergens').value = 'Milk (Dairy)';
  });

  formRegisterProduct.addEventListener('submit', async (e) => {
    e.preventDefault();
    const apiBase = typeof getApiBase === 'function' ? getApiBase() : '';

    const name = document.getElementById('prodName').value.trim();
    const brand = document.getElementById('prodBrand').value.trim();
    const category = document.getElementById('prodCategory').value;
    const manufacturer = document.getElementById('prodManufacturer').value.trim();
    const ingRaw = document.getElementById('prodIngredients').value.trim();
    const allRaw = document.getElementById('prodAllergens').value.trim();

    const ingredients = ingRaw ? ingRaw.split(',').map((s) => s.trim()).filter(Boolean) : [];
    const declared_allergens = allRaw ? allRaw.split(',').map((s) => s.trim()).filter(Boolean) : [];

    try {
      const res = await fetch(`${apiBase}/api/v1/registry/products`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name,
          brand,
          category,
          manufacturer: manufacturer || null,
          ingredients,
          declared_allergens,
          data_source: 'MANUFACTURER_PORTAL',
        }),
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Product registration failed.');
      }

      const prod = await res.json();
      lastRegisteredProductId = prod.product_id;

      prodSuccessBox.style.display = 'block';
      prodSuccessSummary.textContent = `Master record for "${prod.name}" (${prod.brand}) has been registered.`;
      prodSuccessId.textContent = prod.product_id;
      formRegisterProduct.reset();

      // Scroll to notification
      prodSuccessBox.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    } catch (err) {
      alert(`Registration error: ${err.message}`);
    }
  });

  document.getElementById('btnCreateBatchForNewProd').addEventListener('click', () => {
    switchTab('batches');
    if (lastRegisteredProductId) {
      const sel = document.getElementById('batchProductSelect');
      sel.value = lastRegisteredProductId;
    }
  });

  document.getElementById('btnRegisterAnotherProd').addEventListener('click', () => {
    prodSuccessBox.style.display = 'none';
    document.getElementById('prodName').focus();
  });

  // =========================================================================
  // BATCH MANAGEMENT
  // =========================================================================

  const formCreateBatch = document.getElementById('formCreateBatch');
  const batchProductSelect = document.getElementById('batchProductSelect');
  const batchSuccessFeedback = document.getElementById('batchSuccessFeedback');
  const mfgBatchesGrid = document.getElementById('mfgBatchesGrid');
  const batchCountBadge = document.getElementById('batchCountBadge');

  async function loadBatchesSection() {
    const apiBase = typeof getApiBase === 'function' ? getApiBase() : '';
    
    // 1. Populate product dropdown
    try {
      const pRes = await fetch(`${apiBase}/api/v1/registry/products`);
      if (pRes.ok) {
        const prods = await pRes.json();
        const curVal = batchProductSelect.value;
        batchProductSelect.innerHTML = '<option value="">-- Select Registered Product --</option>';
        prods.forEach((p) => {
          const opt = document.createElement('option');
          opt.value = p.product_id;
          opt.textContent = `${p.name} (${p.brand}) [${p.product_id}]`;
          batchProductSelect.appendChild(opt);
        });
        if (curVal) batchProductSelect.value = curVal;
      }
    } catch (e) {
      console.warn('Error fetching products for batch select:', e);
    }

    // 2. Fetch and render batches grid
    try {
      const clientOrigin = window.location.origin;
      const bRes = await fetch(`${apiBase}/api/v1/registry/batches?base_url=${encodeURIComponent(clientOrigin)}`);
      if (bRes.ok) {
        const batches = await bRes.json();
        batchCountBadge.textContent = batches.length;
        mfgBatchesGrid.innerHTML = '';
        if (batches.length === 0) {
          mfgBatchesGrid.innerHTML = '<div style="color:var(--text-muted);font-size:0.85rem;">No production batches created yet.</div>';
          return;
        }

        batches.slice().reverse().forEach((b) => {
          const card = document.createElement('div');
          card.className = 'card';
          card.style.cssText = 'display:flex;flex-direction:column;justify-content:space-between;';

          let statusBadge = '<span class="tag-pill" style="background:var(--soft-mint);color:var(--primary-dark);font-size:0.7rem;font-weight:700;">✓ REGISTERED</span>';
          if (b.recall_status === 'RECALLED_BATCH') {
            statusBadge = '<span class="tag-pill" style="background:var(--soft-coral);color:var(--danger-text);font-size:0.7rem;font-weight:700;">🚨 RECALLED</span>';
          } else if (b.qr_identifier.includes('INCOMPLETE') || !b.manufacturing_date) {
            statusBadge = '<span class="tag-pill" style="background:var(--pale-yellow);color:#92400E;font-size:0.7rem;font-weight:700;">⚠️ INCOMPLETE</span>';
          }

          card.innerHTML = `
            <div>
              <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:0.5rem;">
                <span style="font-size:0.7rem;font-weight:700;color:var(--text-muted);text-transform:uppercase;">Batch #${b.batch_number}</span>
                ${statusBadge}
              </div>
              <h3 style="font-size:1.05rem;font-weight:800;color:var(--text-primary);margin-bottom:0.25rem;">${b.product_name || 'Registered Product'}</h3>
              <div style="font-size:0.775rem;color:var(--text-muted);margin-bottom:0.75rem;">${b.product_brand || ''} • ID: <code style="color:var(--primary);">${b.product_id}</code></div>

              <div style="background:var(--bg-subtle);padding:0.65rem 0.85rem;border-radius:var(--radius-sm);font-size:0.775rem;margin-bottom:1rem;">
                <div style="display:flex;justify-content:space-between;margin-bottom:0.2rem;">
                  <span style="color:var(--text-muted);">Mfg Date:</span>
                  <strong>${b.manufacturing_date || 'Not declared'}</strong>
                </div>
                <div style="display:flex;justify-content:space-between;">
                  <span style="color:var(--text-muted);">Expiry Decl:</span>
                  <strong style="text-align:right;max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${b.expiry_declaration || 'Not declared'}</strong>
                </div>
              </div>
            </div>

            <div>
              <div style="font-size:0.725rem;font-family:monospace;color:var(--text-muted);margin-bottom:0.75rem;">
                QR Token: <strong style="color:var(--primary);">${b.qr_identifier}</strong>
              </div>
              <div style="display:flex;gap:0.4rem;flex-wrap:wrap;">
                <button class="btn-pill btn-pill-secondary" style="font-size:0.75rem;padding:0.35rem 0.75rem;" onclick="window.viewQrForBatch('${b.batch_id}')">
                  🔲 View QR
                </button>
                <button class="btn-pill btn-pill-secondary" style="font-size:0.75rem;padding:0.35rem 0.75rem;" onclick="window.previewBatchConsumer('${b.batch_id}')">
                  👁️ Consumer Preview
                </button>
                <a href="${apiBase}/api/v1/registry/qr/${b.batch_id}/image?base_url=${encodeURIComponent(clientOrigin)}" download class="btn-pill btn-pill-secondary" style="font-size:0.75rem;padding:0.35rem 0.75rem;text-decoration:none;">
                  ⬇ PNG
                </a>
              </div>
            </div>
          `;
          mfgBatchesGrid.appendChild(card);
        });
      }
    } catch (e) {
      console.warn('Error fetching batches grid:', e);
    }
  }

  formCreateBatch.addEventListener('submit', async (e) => {
    e.preventDefault();
    const apiBase = typeof getApiBase === 'function' ? getApiBase() : '';

    const product_id = batchProductSelect.value;
    const batch_number = document.getElementById('batchNumber').value.trim();
    const manufacturing_date = document.getElementById('batchMfgDate').value;
    const expiry_declaration = document.getElementById('batchExpiryDecl').value.trim();

    if (!product_id) {
      alert('Please select an associated product.');
      return;
    }

    try {
      const clientOrigin = window.location.origin;
      const res = await fetch(`${apiBase}/api/v1/registry/batches?base_url=${encodeURIComponent(clientOrigin)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          product_id,
          batch_number,
          manufacturing_date: manufacturing_date || null,
          expiry_declaration: expiry_declaration || null,
        }),
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Batch creation failed.');
      }

      const batch = await res.json();
      batchSuccessFeedback.style.display = 'block';
      batchSuccessFeedback.innerHTML = `
        <strong>✓ Batch Created Successfully!</strong>
        <div>Batch #${batch.batch_number} registered with QR token: <code style="font-weight:700;">${batch.qr_identifier}</code></div>
      `;

      formCreateBatch.reset();
      loadBatchesSection();
    } catch (err) {
      alert(`Batch creation error: ${err.message}`);
    }
  });

  // =========================================================================
  // QR CODE GENERATOR & EXPORT
  // =========================================================================

  const qrBatchSelector = document.getElementById('qrBatchSelector');
  const qrPlaceholder = document.getElementById('qrPlaceholder');
  const qrContentBox = document.getElementById('qrContentBox');
  const qrDisplayProdName = document.getElementById('qrDisplayProdName');
  const qrDisplayBatchNum = document.getElementById('qrDisplayBatchNum');
  const qrDisplayImg = document.getElementById('qrDisplayImg');
  const qrDisplayToken = document.getElementById('qrDisplayToken');
  const btnDownloadQrPng = document.getElementById('btnDownloadQrPng');
  const btnPrintQr = document.getElementById('btnPrintQr');
  const btnPreviewConsumerView = document.getElementById('btnPreviewConsumerView');
  let currentQrBatchId = null;

  async function populateQrSelector(preselectBatchId = null) {
    const apiBase = typeof getApiBase === 'function' ? getApiBase() : '';
    try {
      const res = await fetch(`${apiBase}/api/v1/registry/batches`);
      if (res.ok) {
        const batches = await res.json();
        qrBatchSelector.innerHTML = '<option value="">-- Choose a Batch to Inspect --</option>';
        batches.forEach((b) => {
          const opt = document.createElement('option');
          opt.value = b.batch_id;
          opt.textContent = `Batch #${b.batch_number} - ${b.product_name} (${b.qr_identifier})`;
          qrBatchSelector.appendChild(opt);
        });

        if (preselectBatchId) {
          qrBatchSelector.value = preselectBatchId;
          displayQrForBatch(preselectBatchId);
        } else if (currentQrBatchId) {
          qrBatchSelector.value = currentQrBatchId;
        }
      }
    } catch (e) {
      console.warn('Error populating QR batch selector:', e);
    }
  }

  async function displayQrForBatch(batchId) {
    if (!batchId) {
      qrPlaceholder.style.display = 'block';
      qrContentBox.style.display = 'none';
      return;
    }

    currentQrBatchId = batchId;
    const apiBase = typeof getApiBase === 'function' ? getApiBase() : '';
    const clientOrigin = window.location.origin;

    try {
      const res = await fetch(`${apiBase}/api/v1/registry/qr/${batchId}?base_url=${encodeURIComponent(clientOrigin)}`);
      if (!res.ok) throw new Error('Failed to retrieve QR code metadata');
      const data = await res.json();

      // Retrieve batch details for product name
      const bRes = await fetch(`${apiBase}/api/v1/registry/batches/${batchId}?base_url=${encodeURIComponent(clientOrigin)}`);
      const bData = bRes.ok ? await bRes.json() : {};

      qrPlaceholder.style.display = 'none';
      qrContentBox.style.display = 'block';

      qrDisplayProdName.textContent = (bData.product && bData.product.name) || 'Registered Commodity';
      qrDisplayBatchNum.textContent = `Batch Number: ${data.batch_number || bData.batch_number}`;
      qrDisplayImg.src = data.qr_image_data_uri;
      qrDisplayToken.textContent = data.qr_identifier;

      const effectiveUrl = data.verification_url || `${clientOrigin}/verify.html?token=${data.qr_identifier}`;
      const qrDisplayUrlLink = document.getElementById('qrDisplayUrlLink');
      if (qrDisplayUrlLink) {
        qrDisplayUrlLink.href = effectiveUrl;
        qrDisplayUrlLink.textContent = effectiveUrl;
      }

      btnDownloadQrPng.href = `${apiBase}/api/v1/registry/qr/${batchId}/image?base_url=${encodeURIComponent(clientOrigin)}`;
    } catch (err) {
      alert(`Could not display QR code: ${err.message}`);
    }
  }

  qrBatchSelector.addEventListener('change', () => {
    displayQrForBatch(qrBatchSelector.value);
  });

  btnPrintQr.addEventListener('click', () => {
    window.print();
  });

  btnPreviewConsumerView.addEventListener('click', () => {
    if (currentQrBatchId) {
      switchTab('preview');
      populatePreviewSelector(currentQrBatchId);
    }
  });

  // Global helper to switch to QR tab from any card
  window.viewQrForBatch = function (batchId) {
    switchTab('qr');
    populateQrSelector(batchId);
  };

  // =========================================================================
  // CONSUMER VERIFICATION PREVIEW
  // =========================================================================

  const previewBatchSelect = document.getElementById('previewBatchSelect');
  const previewResultContainer = document.getElementById('previewResultContainer');

  async function populatePreviewSelector(preselectBatchId = null) {
    const apiBase = typeof getApiBase === 'function' ? getApiBase() : '';
    try {
      const res = await fetch(`${apiBase}/api/v1/registry/batches`);
      if (res.ok) {
        const batches = await res.json();
        previewBatchSelect.innerHTML = '<option value="">-- Choose Batch to Preview --</option>';
        batches.forEach((b) => {
          const opt = document.createElement('option');
          opt.value = b.batch_id;
          opt.dataset.qr = b.qr_identifier;
          opt.textContent = `Batch #${b.batch_number} - ${b.product_name} (${b.qr_identifier})`;
          previewBatchSelect.appendChild(opt);
        });

        if (preselectBatchId) {
          previewBatchSelect.value = preselectBatchId;
          const selectedOpt = previewBatchSelect.querySelector(`option[value="${preselectBatchId}"]`);
          if (selectedOpt) renderPreviewForQr(selectedOpt.dataset.qr);
        }
      }
    } catch (e) {
      console.warn('Error populating preview selector:', e);
    }
  }

  previewBatchSelect.addEventListener('change', () => {
    const selectedOpt = previewBatchSelect.options[previewBatchSelect.selectedIndex];
    if (selectedOpt && selectedOpt.dataset.qr) {
      renderPreviewForQr(selectedOpt.dataset.qr);
    } else {
      previewResultContainer.innerHTML = '<div class="card" style="text-align:center;padding:2.5rem 1rem;color:var(--text-muted);">Select a batch above to render the consumer verification view.</div>';
    }
  });

  async function renderPreviewForQr(qrToken) {
    const apiBase = typeof getApiBase === 'function' ? getApiBase() : '';
    previewResultContainer.innerHTML = '<div class="card" style="text-align:center;padding:2rem;"><div class="spinner" style="margin:0 auto 0.75rem auto;width:28px;height:28px;"></div>Rendering consumer view...</div>';

    try {
      const res = await fetch(`${apiBase}/api/v1/verify/${encodeURIComponent(qrToken)}`);
      const data = await res.json();

      const status = data.verification_status;
      let bannerBg = 'background:var(--soft-mint);border-left:6px solid var(--primary);color:var(--primary-dark);';
      let statusIcon = '✅';
      let statusTitle = 'Registered Record Verified';
      let statusText = 'Valid registered batch record in FoodSure 360 registry.';

      if (status === 'RECALLED_BATCH') {
        bannerBg = 'background:var(--soft-coral);border-left:6px solid var(--danger);color:var(--danger-text);';
        statusIcon = '🚨';
        statusTitle = 'Active Simulated Recall Advisory';
        statusText = 'Precautionary active recall notice applies to this batch.';
      } else if (status === 'INCOMPLETE_RECORD') {
        bannerBg = 'background:var(--pale-yellow);border-left:6px solid var(--warning);color:var(--warning-text);';
        statusIcon = '⚠️';
        statusTitle = 'Incomplete Registry Record';
        statusText = 'Essential manufacturing or expiry declarations are missing.';
      }

      const prod = data.product || {};
      const batch = data.batch || {};
      const exp = data.expiry_assessment || {};

      previewResultContainer.innerHTML = `
        <div class="card">
          
          <div style="padding:1rem 1.25rem;border-radius:var(--radius-md);margin-bottom:1.25rem;display:flex;align-items:flex-start;gap:0.85rem;${bannerBg}">
            <div style="font-size:1.8rem;line-height:1;">${statusIcon}</div>
            <div>
              <h3 style="font-size:1.05rem;font-weight:800;margin-bottom:0.15rem;">${statusTitle}</h3>
              <p style="font-size:0.825rem;line-height:1.4;">${statusText}</p>
            </div>
          </div>

          ${data.recall && data.recall.status === 'RECALLED_BATCH' ? `
            <div style="background:#FFF1F2;border:1px solid #FECDD3;border-radius:var(--radius-sm);padding:0.75rem 1rem;margin-bottom:1rem;font-size:0.8rem;color:#991B1B;">
              <strong>Active Recall Reason:</strong> ${data.recall.reason}
            </div>
          ` : ''}

          <div class="detail-grid" style="grid-template-columns:1fr 1fr;gap:0.75rem;margin-bottom:1rem;">
            <div class="detail-item">
              <div class="detail-item-label">Product Name</div>
              <div class="detail-item-value">${prod.name || 'Not available'}</div>
            </div>
            <div class="detail-item">
              <div class="detail-item-label">Brand</div>
              <div class="detail-item-value">${prod.brand || 'Not available'}</div>
            </div>
            <div class="detail-item">
              <div class="detail-item-label">Batch Number</div>
              <div class="detail-item-value">${batch.batch_number || 'Not available'}</div>
            </div>
            <div class="detail-item">
              <div class="detail-item-label">QR Token</div>
              <div class="detail-item-value" style="font-family:monospace;font-size:0.825rem;color:var(--primary);">${batch.qr_identifier || qrToken}</div>
            </div>
          </div>

          <!-- Expiry Assessment Box -->
          <div style="background:var(--bg-subtle);border-radius:var(--radius-sm);padding:0.85rem 1rem;margin-bottom:1rem;border:1px solid var(--border-light);">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.4rem;">
              <strong style="font-size:0.85rem;color:var(--text-primary);">⏱️ Expiry Assessment</strong>
              <span class="tag-pill" style="font-size:0.65rem;font-weight:700;">${exp.state || 'INCONCLUSIVE'}</span>
            </div>
            <div style="font-size:0.8rem;color:var(--text-secondary);line-height:1.4;">
              ${exp.explanation || 'No date assessment available.'}
            </div>
          </div>

          <!-- Allergens & Ingredients -->
          <div style="margin-bottom:1rem;">
            <div style="font-size:0.725rem;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:0.35rem;">Declared Allergens:</div>
            <div>
              ${prod.declared_allergens && prod.declared_allergens.length > 0
                ? prod.declared_allergens.map((a) => `<span class="tag-pill allergen" style="font-size:0.75rem;">⚠️ ${a}</span>`).join(' ')
                : '<span style="font-size:0.8rem;color:var(--text-muted);">None declared</span>'
              }
            </div>
          </div>

          <div style="border-top:1px solid var(--border-light);padding-top:0.75rem;font-size:0.725rem;color:var(--text-muted);line-height:1.45;">
            <strong>Mandatory Consumer Notice:</strong> FoodSure 360 verifies records available in its registry. A matching record does not independently establish that a physical package is genuine or untampered with. Record verification and expiry assessment do not guarantee food safety.
          </div>

        </div>
      `;
    } catch (err) {
      previewResultContainer.innerHTML = `<div class="card" style="color:var(--danger);padding:1.5rem;">Failed to render preview: ${err.message}</div>`;
    }
  }

  // Global helper to preview batch from any card
  window.previewBatchConsumer = function (batchId) {
    switchTab('preview');
    populatePreviewSelector(batchId);
  };

  // Initial Load
  loadOverviewData();

})();
