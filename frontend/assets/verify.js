/**
 * FoodSure 360 — QR Verification & Batch Traceability Controller
 * 
 * Handles:
 * - Camera stream lifecycle and BarcodeDetector QR scanning
 * - File-based QR image scanning fallback
 * - Manual identifier entry with input normalization
 * - Interactive food chip test scroller populated from live backend
 * - Debouncing & duplicate request prevention
 * - Backend API verification (GET /api/v1/verify/{code})
 * - Visual result state rendering (VERIFIED_RECORD, RECALLED_BATCH, INCOMPLETE_RECORD, UNKNOWN_CODE)
 * - Expiry-Date assessment integration (NOT_EXPIRED, EXPIRED, INCONCLUSIVE)
 * - Allergen alerts & ingredients display
 * - Data provenance & mandatory regulatory disclaimers
 * - Complaint prototype intake & future integration documentation
 */

(function () {
  'use strict';

  // Helper for API base if defined in app.js
  const apiBase = typeof getApiBase === 'function' ? getApiBase() : '';

  // DOM Elements - Hero & Scanner Controls
  const btnHeroScan = document.getElementById('btnHeroScan');
  const btnHeroEnterCode = document.getElementById('btnHeroEnterCode');
  const btnStopCamera = document.getElementById('btnStopCamera');
  const btnToggleCamera = document.getElementById('btnToggleCamera');
  const btnCameraIcon = document.getElementById('btnCameraIcon');
  const btnCameraText = document.getElementById('btnCameraText');

  const scannerSection = document.getElementById('scannerSection');
  const scannerVideo = document.getElementById('scannerVideo');
  const scannerPlaceholder = document.getElementById('scannerPlaceholder');
  const scannerCrosshairs = document.getElementById('scannerCrosshairs');
  const scannerLaser = document.getElementById('scannerLaser');
  const scannerAlert = document.getElementById('scannerAlert');
  const scannerStatusBadge = document.getElementById('scannerStatusBadge');
  const qrFileInput = document.getElementById('qrFileInput');

  // Manual Input Elements
  const manualCodeInput = document.getElementById('manualCodeInput');
  const btnVerifyManual = document.getElementById('btnVerifyManual');

  // Demo Chips & Batches List
  const demoChipsScroller = document.getElementById('demoChipsScroller');
  const demoBatchesList = document.getElementById('demoBatchesList');
  const demoQrBox = document.getElementById('demoQrBox');
  const demoQrImage = document.getElementById('demoQrImage');
  const demoQrTitle = document.getElementById('demoQrTitle');
  const demoQrIdentifier = document.getElementById('demoQrIdentifier');
  const demoQrPayload = document.getElementById('demoQrPayload');
  const btnVerifySelectedDemo = document.getElementById('btnVerifySelectedDemo');
  const btnDownloadDemoQr = document.getElementById('btnDownloadDemoQr');

  // Verification Results Card & Loading
  const verificationLoadingBox = document.getElementById('verificationLoadingBox');
  const verificationResultsCard = document.getElementById('verificationResultsCard');
  const btnRetryVerification = document.getElementById('btnRetryVerification');

  // Result Fields
  const resultStatusBadge = document.getElementById('resultStatusBadge');
  const resultStatusBanner = document.getElementById('resultStatusBanner');
  const resultBannerIcon = document.getElementById('resultBannerIcon');
  const resultBannerTitle = document.getElementById('resultBannerTitle');
  const resultBannerMessage = document.getElementById('resultBannerMessage');
  const recallAlertBox = document.getElementById('recallAlertBox');
  const recallReasonText = document.getElementById('recallReasonText');
  const recallSourceText = document.getElementById('recallSourceText');

  const resProductName = document.getElementById('resProductName');
  const resBrand = document.getElementById('resBrand');
  const resCategory = document.getElementById('resCategory') || document.getElementById('resCategoryPill');
  const resProductId = document.getElementById('resProductId');
  const resBatchNumber = document.getElementById('resBatchNumber');
  const resQrIdentifier = document.getElementById('resQrIdentifier');
  const resManufacturer = document.getElementById('resManufacturer');
  const resAllergensContainer = document.getElementById('resAllergensContainer');
  const resIngredientsContainer = document.getElementById('resIngredientsContainer');

  const resExpiryBadge = document.getElementById('resExpiryBadge');
  const resMfgDate = document.getElementById('resMfgDate');
  const resExpiryDecl = document.getElementById('resExpiryDecl');
  const resParsedDate = document.getElementById('resParsedDate');
  const resExpiryExplanation = document.getElementById('resExpiryExplanation');
  const resDataSource = document.getElementById('resDataSource');
  const resVerifiedAtText = document.getElementById('resVerifiedAtText');

  // Complaint Modal Elements
  const btnOpenComplaintModal = document.getElementById('btnOpenComplaintModal');
  const complaintModal = document.getElementById('complaintModal');
  const btnCloseComplaintModal = document.getElementById('btnCloseComplaintModal');
  const btnCancelComplaint = document.getElementById('btnCancelComplaint');
  const complaintForm = document.getElementById('complaintForm');
  const cmpProductId = document.getElementById('cmpProductId');
  const cmpBatchId = document.getElementById('cmpBatchId');
  const cmpCategory = document.getElementById('cmpCategory');
  const cmpDescription = document.getElementById('cmpDescription');
  const cmpContact = document.getElementById('cmpContact');
  const complaintFeedbackBox = document.getElementById('complaintFeedbackBox');

  // Controller State
  let cameraStream = null;
  let isScanning = false;
  let scanAnimationId = null;
  let barcodeDetector = null;
  let isVerifying = false;
  let lastVerifiedCode = null;
  let selectedDemoBatch = null;

  // Initialize BarcodeDetector if available
  if ('BarcodeDetector' in window) {
    try {
      barcodeDetector = new BarcodeDetector({ formats: ['qr_code'] });
    } catch (e) {
      console.warn('BarcodeDetector format qr_code initialization error:', e);
    }
  }

  // =========================================================================
  // CAMERA SCANNER MANAGEMENT
  // =========================================================================

  function showScannerAlert(type, message) {
    if (!scannerAlert) return;
    scannerAlert.style.display = 'block';
    if (type === 'error') {
      scannerAlert.style.background = '#fef2f2';
      scannerAlert.style.color = '#991b1b';
      scannerAlert.style.border = '1px solid #fecdd3';
    } else if (type === 'warning') {
      scannerAlert.style.background = '#fffbeb';
      scannerAlert.style.color = '#92400e';
      scannerAlert.style.border = '1px solid #fde68a';
    } else {
      scannerAlert.style.background = '#f0fdf4';
      scannerAlert.style.color = '#166534';
      scannerAlert.style.border = '1px solid #bbf7d0';
    }
    scannerAlert.textContent = message;
  }

  function hideScannerAlert() {
    if (scannerAlert) {
      scannerAlert.style.display = 'none';
      scannerAlert.textContent = '';
    }
  }

  async function startCameraScanner() {
    hideScannerAlert();

    if (scannerSection) scannerSection.style.display = 'block';

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showScannerAlert('error', 'Camera access (getUserMedia) is not supported by this browser environment or requires an HTTPS / localhost connection.');
      if (scannerStatusBadge) {
        scannerStatusBadge.textContent = 'Camera Unavailable';
        scannerStatusBadge.className = 'badge badge-neutral';
      }
      return;
    }

    try {
      if (scannerStatusBadge) {
        scannerStatusBadge.textContent = 'Requesting Permission...';
      }

      cameraStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });

      if (scannerVideo) {
        scannerVideo.srcObject = cameraStream;
        scannerVideo.style.display = 'block';
        await scannerVideo.play();
      }

      if (scannerPlaceholder) scannerPlaceholder.style.display = 'none';
      if (scannerCrosshairs) scannerCrosshairs.style.display = 'block';
      if (scannerLaser) scannerLaser.style.display = 'block';

      isScanning = true;

      if (btnCameraIcon) btnCameraIcon.textContent = '⏹';
      if (btnCameraText) btnCameraText.textContent = 'Stop Scanner';
      if (btnToggleCamera) {
        btnToggleCamera.classList.remove('btn-primary');
        btnToggleCamera.classList.add('btn-secondary');
      }

      if (scannerStatusBadge) {
        scannerStatusBadge.textContent = 'Scanning...';
        scannerStatusBadge.className = 'badge badge-compliant';
      }

      // Start detection loop
      startScanFrameLoop();
    } catch (err) {
      console.error('Camera startup error:', err);
      stopCameraScanner();

      if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
        showScannerAlert('error', 'Camera permission was denied. Please allow camera access in your browser settings, or enter the identifier manually.');
      } else if (err.name === 'NotFoundError' || err.name === 'DevicesNotFoundError') {
        showScannerAlert('error', 'No video camera device was found on this workstation. Use manual code entry or upload an image.');
      } else {
        showScannerAlert('error', `Could not start camera: ${err.message}. Manual identifier entry is available.`);
      }

      if (scannerStatusBadge) {
        scannerStatusBadge.textContent = 'Camera Error';
        scannerStatusBadge.className = 'badge badge-non-compliant';
      }
    }
  }

  function stopCameraScanner() {
    isScanning = false;
    if (scanAnimationId) {
      cancelAnimationFrame(scanAnimationId);
      scanAnimationId = null;
    }

    if (cameraStream) {
      cameraStream.getTracks().forEach((track) => track.stop());
      cameraStream = null;
    }

    if (scannerVideo) {
      scannerVideo.srcObject = null;
      scannerVideo.style.display = 'none';
    }

    if (scannerPlaceholder) scannerPlaceholder.style.display = 'block';
    if (scannerCrosshairs) scannerCrosshairs.style.display = 'none';
    if (scannerLaser) scannerLaser.style.display = 'none';

    if (btnCameraIcon) btnCameraIcon.textContent = '▶';
    if (btnCameraText) btnCameraText.textContent = 'Start Camera Scanner';
    if (btnToggleCamera) {
      btnToggleCamera.classList.add('btn-primary');
      btnToggleCamera.classList.remove('btn-secondary');
    }

    if (scannerStatusBadge) {
      scannerStatusBadge.textContent = 'Scanner Stopped';
      scannerStatusBadge.className = 'badge badge-neutral';
    }
  }

  // Bind Camera triggers
  if (btnHeroScan) {
    btnHeroScan.addEventListener('click', () => {
      startCameraScanner();
      if (scannerSection) {
        scannerSection.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    });
  }

  if (btnStopCamera) {
    btnStopCamera.addEventListener('click', () => {
      stopCameraScanner();
      if (scannerSection) scannerSection.style.display = 'none';
    });
  }

  if (btnToggleCamera) {
    btnToggleCamera.addEventListener('click', () => {
      if (isScanning) {
        stopCameraScanner();
      } else {
        startCameraScanner();
      }
    });
  }

  if (btnHeroEnterCode) {
    btnHeroEnterCode.addEventListener('click', () => {
      if (manualCodeInput) {
        manualCodeInput.focus();
        manualCodeInput.select();
        manualCodeInput.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    });
  }

  // Release camera on tab hide or window unload
  window.addEventListener('beforeunload', stopCameraScanner);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && isScanning) {
      stopCameraScanner();
    }
  });

  // Continuous frame analysis
  async function startScanFrameLoop() {
    if (!isScanning) return;

    if (scannerVideo && scannerVideo.readyState === scannerVideo.HAVE_ENOUGH_DATA) {
      if (barcodeDetector) {
        try {
          const barcodes = await barcodeDetector.detect(scannerVideo);
          if (barcodes && barcodes.length > 0) {
            const rawValue = barcodes[0].rawValue;
            if (rawValue && rawValue !== lastVerifiedCode && !isVerifying) {
              console.log('[QR SCANNER] Detected raw payload:', rawValue);
              handleScannedCode(rawValue);
              return;
            }
          }
        } catch (scanErr) {
          // Frame decode skip
        }
      }
    }

    scanAnimationId = requestAnimationFrame(startScanFrameLoop);
  }

  // Handle scanned result with duplicate guard
  function handleScannedCode(code) {
    if (isVerifying) return;
    lastVerifiedCode = code;
    showScannerAlert('success', `QR Code Detected: ${code}`);

    stopCameraScanner();
    if (scannerSection) scannerSection.style.display = 'none';

    verifyIdentifier(code);
  }

  // Scan uploaded QR code image file
  if (qrFileInput) {
    qrFileInput.addEventListener('change', async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;

      hideScannerAlert();
      if (scannerStatusBadge) scannerStatusBadge.textContent = 'Processing Image...';

      try {
        const imgBitmap = await createImageBitmap(file);
        if (barcodeDetector) {
          const barcodes = await barcodeDetector.detect(imgBitmap);
          if (barcodes && barcodes.length > 0) {
            const raw = barcodes[0].rawValue;
            handleScannedCode(raw);
            return;
          }
        }

        // Canvas fallback for BarcodeDetector
        const canvas = document.createElement('canvas');
        canvas.width = imgBitmap.width;
        canvas.height = imgBitmap.height;
        const ctx = canvas.getContext('2d');
        ctx.drawImage(imgBitmap, 0, 0);

        if (barcodeDetector) {
          const barcodes = await barcodeDetector.detect(canvas);
          if (barcodes && barcodes.length > 0) {
            handleScannedCode(barcodes[0].rawValue);
            return;
          }
        }

        showScannerAlert('warning', 'Could not detect a valid QR code in the uploaded image. Please enter the identifier manually.');
        if (scannerStatusBadge) scannerStatusBadge.textContent = 'No QR Detected';
      } catch (imgErr) {
        console.error('Image scan failure:', imgErr);
        showScannerAlert('error', `Failed to read image: ${imgErr.message}. Manual entry is available.`);
        if (scannerStatusBadge) scannerStatusBadge.textContent = 'Read Error';
      } finally {
        qrFileInput.value = '';
      }
    });
  }

  // =========================================================================
  // MANUAL ENTRY
  // =========================================================================

  if (btnVerifyManual && manualCodeInput) {
    btnVerifyManual.addEventListener('click', () => {
      const code = manualCodeInput.value.trim();
      if (!code) {
        alert('Please enter a verification identifier.');
        manualCodeInput.focus();
        return;
      }
      verifyIdentifier(code);
    });

    manualCodeInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        btnVerifyManual.click();
      }
    });
  }

  // =========================================================================
  // DEMO DATASET LOADER & CHIP SCROLLER
  // =========================================================================

  function getCategoryEmoji(catName, prodName) {
    const text = `${catName || ''} ${prodName || ''}`.toLowerCase();
    if (text.includes('oat') || text.includes('grain') || text.includes('cereal') || text.includes('flour')) return '🌾';
    if (text.includes('chip') || text.includes('snack') || text.includes('pita') || text.includes('biscuit')) return '🫓';
    if (text.includes('oil') || text.includes('sunflower') || text.includes('fat')) return '🌻';
    if (text.includes('spice') || text.includes('chilli') || text.includes('pepper') || text.includes('masala')) return '🌶️';
    if (text.includes('milk') || text.includes('dairy') || text.includes('cheese') || text.includes('yogurt')) return '🥛';
    if (text.includes('tea') || text.includes('coffee') || text.includes('beverage') || text.includes('juice')) return '🧃';
    if (text.includes('jam') || text.includes('honey') || text.includes('sauce') || text.includes('ketchup')) return '🍯';
    return '🥗';
  }

  async function loadDemoBatches() {
    try {
      const res = await fetch(`${apiBase}/api/v1/registry/batches`);
      if (!res.ok) throw new Error('Could not fetch registered batches');
      const batches = await res.json();

      // Populate interactive Food Chips in consumer portal
      if (demoChipsScroller && batches && batches.length > 0) {
        demoChipsScroller.innerHTML = '';
        batches.forEach((b, index) => {
          const chip = document.createElement('button');
          chip.className = `food-chip ${index === 0 ? 'active' : ''}`;
          chip.setAttribute('data-code', b.qr_identifier);

          const emoji = getCategoryEmoji('', b.product_name);
          let label = b.product_name || 'Product';
          if (b.recall_status === 'RECALLED_BATCH') {
            label += ' (Recalled)';
          } else if (b.qr_identifier.includes('INCOMPLETE') || !b.manufacturing_date) {
            label += ' (Incomplete)';
          } else {
            label += ' (Verified)';
          }

          chip.innerHTML = `<span class="food-chip-icon">${emoji}</span> ${label}`;
          chip.addEventListener('click', () => {
            document.querySelectorAll('.food-chip').forEach((c) => c.classList.remove('active'));
            chip.classList.add('active');
            if (manualCodeInput) manualCodeInput.value = b.qr_identifier;
            verifyIdentifier(b.qr_identifier);
          });
          demoChipsScroller.appendChild(chip);
        });

        // Add Negative Test Unknown Chip
        const unknownChip = document.createElement('button');
        unknownChip.className = 'food-chip';
        unknownChip.setAttribute('data-code', 'UNKNOWN-XYZ-999');
        unknownChip.innerHTML = `<span class="food-chip-icon">❓</span> Unknown Code (Negative Test)`;
        unknownChip.addEventListener('click', () => {
          document.querySelectorAll('.food-chip').forEach((c) => c.classList.remove('active'));
          unknownChip.classList.add('active');
          if (manualCodeInput) manualCodeInput.value = 'UNKNOWN-XYZ-999';
          verifyIdentifier('UNKNOWN-XYZ-999');
        });
        demoChipsScroller.appendChild(unknownChip);
      }

      // Populate legacy demoBatchesList if present
      if (demoBatchesList) {
        demoBatchesList.innerHTML = '';
        batches.forEach((b) => {
          const card = document.createElement('div');
          card.className = 'demo-batch-card';

          let statusBadge = '<span class="badge badge-compliant" style="font-size: 0.65rem;">Active</span>';
          if (b.recall_status === 'RECALLED_BATCH') {
            statusBadge = '<span class="badge badge-recalled" style="font-size: 0.65rem;">Recalled</span>';
          } else if (b.qr_identifier.includes('INCOMPLETE') || !b.manufacturing_date) {
            statusBadge = '<span class="badge badge-incomplete" style="font-size: 0.65rem;">Incomplete</span>';
          }

          card.innerHTML = `
            <div>
              <div style="font-weight: 600; font-size: 0.85rem; color: var(--text-primary);">${b.product_name || 'Demo Product'}</div>
              <div style="font-size: 0.725rem; color: var(--text-muted); font-family: monospace;">Batch: ${b.batch_number} • ID: ${b.qr_identifier}</div>
            </div>
            <div>${statusBadge}</div>
          `;

          card.addEventListener('click', () => {
            document.querySelectorAll('.demo-batch-card').forEach((c) => c.classList.remove('active'));
            card.classList.add('active');
            selectDemoBatch(b);
          });

          demoBatchesList.appendChild(card);
        });

        if (batches.length > 0) {
          demoBatchesList.children[0].classList.add('active');
          selectDemoBatch(batches[0]);
        }
      }
    } catch (err) {
      console.warn('Error fetching demo batches:', err);
    }
  }

  function selectDemoBatch(batch) {
    selectedDemoBatch = batch;
    if (manualCodeInput) manualCodeInput.value = batch.qr_identifier;

    if (demoQrBox) demoQrBox.style.display = 'block';
    if (demoQrTitle) demoQrTitle.textContent = `${batch.product_name} (${batch.product_brand || ''})`;
    if (demoQrIdentifier) demoQrIdentifier.textContent = batch.qr_identifier;
    if (demoQrPayload) demoQrPayload.textContent = `Batch #${batch.batch_number} • Encoded Token: ${batch.qr_identifier}`;

    if (demoQrImage && batch.qr_image_data_uri) {
      demoQrImage.src = batch.qr_image_data_uri;
    }

    if (btnDownloadDemoQr) {
      btnDownloadDemoQr.href = `${apiBase}/api/v1/registry/qr/${batch.batch_id}/image`;
    }
  }

  if (btnVerifySelectedDemo) {
    btnVerifySelectedDemo.addEventListener('click', () => {
      if (selectedDemoBatch) {
        verifyIdentifier(selectedDemoBatch.qr_identifier);
      }
    });
  }

  // =========================================================================
  // API VERIFICATION CALL & RESULT RENDERING
  // =========================================================================

  function extractTokenFromInput(raw) {
    if (!raw) return '';
    let val = raw.trim();
    if (val.includes('token=')) {
      val = val.split('token=')[1].split('&')[0].split('#')[0];
    } else if (val.includes('code=')) {
      val = val.split('code=')[1].split('&')[0].split('#')[0];
    } else if (val.includes('id=')) {
      val = val.split('id=')[1].split('&')[0].split('#')[0];
    } else if (val.includes('/verify/')) {
      val = val.split('/verify/')[1].split('?')[0].split('#')[0];
    }
    return decodeURIComponent(val).trim();
  }

  function renderMissingTokenError(message) {
    if (verificationLoadingBox) verificationLoadingBox.style.display = 'none';
    if (recallAlertBox) recallAlertBox.style.display = 'none';

    if (resultStatusBanner) {
      resultStatusBanner.className = 'result-status-banner UNKNOWN_CODE';
    }
    if (resultStatusBadge) {
      resultStatusBadge.className = 'tag-pill';
      resultStatusBadge.style.background = '#fef3c7';
      resultStatusBadge.style.color = '#b45309';
      resultStatusBadge.textContent = '⚠️ Missing Token';
    }
    if (resultBannerIcon) resultBannerIcon.textContent = '⚠️';
    if (resultBannerTitle) resultBannerTitle.textContent = 'No Verification Token Supplied';
    if (resultBannerMessage) {
      resultBannerMessage.textContent = message || 'No product verification token was provided in the URL query string. Please scan a valid FoodSure 360 QR code or enter an identifier manually.';
    }

    if (resProductName) resProductName.textContent = 'Not available';
    if (resBrand) resBrand.textContent = 'Not available';
    if (resCategory) resCategory.textContent = 'PACKAGED_FOOD';
    if (resProductId) resProductId.textContent = 'Not available';
    if (resBatchNumber) resBatchNumber.textContent = 'Not available';
    if (resQrIdentifier) resQrIdentifier.textContent = 'None provided';
    if (resManufacturer) resManufacturer.textContent = 'Not available';
    if (resAllergensContainer) resAllergensContainer.innerHTML = '<span style="font-size: 0.85rem; color: var(--text-muted);">Not available</span>';
    if (resIngredientsContainer) resIngredientsContainer.innerHTML = '<span style="font-size: 0.85rem; color: var(--text-muted);">Not available</span>';
    if (resExpiryBadge) {
      resExpiryBadge.textContent = 'NOT_AVAILABLE';
      resExpiryBadge.className = 'badge badge-neutral';
    }
    if (resMfgDate) resMfgDate.textContent = 'Not declared';
    if (resExpiryDecl) resExpiryDecl.textContent = 'Not declared';
    if (resParsedDate) resParsedDate.textContent = 'Not available';
    if (resExpiryExplanation) resExpiryExplanation.textContent = 'A valid packaging token is required to retrieve master dates and assess product validity.';
    if (resDataSource) resDataSource.textContent = 'SYSTEM';
    if (resVerifiedAtText) resVerifiedAtText.textContent = new Date().toLocaleString();

    if (verificationResultsCard) {
      verificationResultsCard.style.display = 'block';
      verificationResultsCard.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  async function verifyIdentifier(identifier) {
    if (isVerifying) return;

    const rawInput = (identifier || '').trim();
    const cleanCode = extractTokenFromInput(rawInput);

    if (!cleanCode) {
      renderMissingTokenError('Please enter or scan a valid product verification token.');
      return;
    }

    isVerifying = true;
    if (manualCodeInput) manualCodeInput.value = cleanCode;

    // Show loading indicator
    if (verificationLoadingBox) verificationLoadingBox.style.display = 'block';
    if (verificationResultsCard) verificationResultsCard.style.display = 'none';
    hideScannerAlert();

    try {
      const encodedId = encodeURIComponent(cleanCode);
      const url = `${apiBase}/api/v1/verify/${encodedId}`;
      console.log('[VERIFY] Calling endpoint:', url);

      const res = await fetch(url);
      const data = await res.json();
      console.log('[VERIFY] Response received:', res.status, data);

      renderVerificationResults(res.status, data, cleanCode);
    } catch (fetchErr) {
      console.error('[VERIFY] Network or server error:', fetchErr);
      renderVerificationError(fetchErr.message, cleanCode);
    } finally {
      isVerifying = false;
      if (verificationLoadingBox) verificationLoadingBox.style.display = 'none';
      if (verificationResultsCard) {
        verificationResultsCard.style.display = 'block';
        verificationResultsCard.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }
  }

  function renderVerificationResults(httpStatus, data, cleanCode) {
    const rawStatus = data.verification_status;
    let status = rawStatus;
    if (httpStatus === 400) {
      status = 'INVALID_TOKEN';
    } else if (httpStatus === 404 || !status) {
      status = 'UNKNOWN_CODE';
    }
    
    if (resultStatusBanner) {
      resultStatusBanner.className = `result-status-banner ${status}`;
    }

    if (recallAlertBox) recallAlertBox.style.display = 'none';

    // 1. Configure Status Banner & Badges
    if (status === 'VERIFIED_RECORD') {
      if (resultStatusBadge) {
        resultStatusBadge.className = 'tag-pill';
        resultStatusBadge.style.background = '#dcfce7';
        resultStatusBadge.style.color = '#15803d';
        resultStatusBadge.textContent = '✓ Verified in Registry';
      }
      if (resultBannerIcon) resultBannerIcon.textContent = '✅';
      if (resultBannerTitle) resultBannerTitle.textContent = 'Registered Product & Batch Verified';
      if (resultBannerMessage) resultBannerMessage.textContent = 'This verification identifier corresponds to a valid registered batch record in the FoodSure 360 registry. Master specifications, declared ingredients, allergens, and expiry dates are retrieved below.';
    } else if (status === 'RECALLED_BATCH') {
      if (resultStatusBadge) {
        resultStatusBadge.className = 'tag-pill';
        resultStatusBadge.style.background = '#fee2e2';
        resultStatusBadge.style.color = '#991b1b';
        resultStatusBadge.textContent = '🚨 Active Recall Advisory';
      }
      if (resultBannerIcon) resultBannerIcon.textContent = '🚨';
      if (resultBannerTitle) resultBannerTitle.textContent = 'Active Simulated Batch Recall Advisory';
      if (resultBannerMessage) resultBannerMessage.textContent = 'PRECAUTIONARY ALERT: A simulated active recall notice applies to this product and batch. Do not distribute or consume this batch pending investigation.';
      
      if (recallAlertBox) {
        recallAlertBox.style.display = 'block';
        if (recallReasonText) recallReasonText.textContent = data.recall && data.recall.reason ? data.recall.reason : 'Simulated recall advisory issued.';
        if (recallSourceText) recallSourceText.textContent = data.recall && data.recall.data_source ? data.recall.data_source : 'SIMULATED_DEMO_DATA';
      }
    } else if (status === 'INCOMPLETE_RECORD') {
      if (resultStatusBadge) {
        resultStatusBadge.className = 'tag-pill';
        resultStatusBadge.style.background = '#fef3c7';
        resultStatusBadge.style.color = '#b45309';
        resultStatusBadge.textContent = '⚠️ Incomplete Record';
      }
      if (resultBannerIcon) resultBannerIcon.textContent = '⚠️';
      if (resultBannerTitle) resultBannerTitle.textContent = 'Incomplete Registry Record Detected';
      if (resultBannerMessage) resultBannerMessage.textContent = 'This verification identifier exists in the registry, but the product or batch record is missing critical statutory declarations (e.g. manufacturer name, declared allergens, or valid manufacturing/expiry dates). It is not certified as complete.';
    } else if (status === 'INVALID_TOKEN') {
      if (resultStatusBadge) {
        resultStatusBadge.className = 'tag-pill';
        resultStatusBadge.style.background = '#fee2e2';
        resultStatusBadge.style.color = '#991b1b';
        resultStatusBadge.textContent = '⚠️ Invalid Token Format';
      }
      if (resultBannerIcon) resultBannerIcon.textContent = '⚠️';
      if (resultBannerTitle) resultBannerTitle.textContent = 'Invalid Verification Token Format';
      if (resultBannerMessage) {
        resultBannerMessage.textContent = (data.recall && data.recall.reason) || 'The provided token is not valid. Verification tokens must contain 4-64 alphanumeric characters, dashes, or underscores.';
      }
    } else {
      // UNKNOWN_CODE
      if (resultStatusBadge) {
        resultStatusBadge.className = 'tag-pill';
        resultStatusBadge.style.background = '#f1f5f9';
        resultStatusBadge.style.color = '#475569';
        resultStatusBadge.textContent = '❓ Unknown Identifier';
      }
      if (resultBannerIcon) resultBannerIcon.textContent = '❓';
      if (resultBannerTitle) resultBannerTitle.textContent = 'Unregistered / Unknown Identifier';
      if (resultBannerMessage) {
        resultBannerMessage.textContent = (data.recall && data.recall.reason) || `No matching product or batch record was found in the FoodSure 360 registry for identifier '${cleanCode}'. It cannot be verified against official declarations or recall records.`;
      }
    }

    // 2. Populate Product & Batch Data (safely using textContent, never fabricated)
    const isSuccess = (status === 'VERIFIED_RECORD' || status === 'RECALLED_BATCH' || status === 'INCOMPLETE_RECORD');
    const prod = isSuccess ? data.product : null;
    const batch = isSuccess ? data.batch : null;

    if (resProductName) resProductName.textContent = prod && prod.name ? prod.name : (isSuccess ? 'Registered Commodity' : 'Unregistered / Unknown Product');
    if (resBrand) resBrand.textContent = prod && prod.brand ? prod.brand : (isSuccess ? 'Not specified' : 'Not available');
    if (resCategory) resCategory.textContent = prod && prod.category ? prod.category : 'PACKAGED_FOOD';
    if (resProductId) resProductId.textContent = prod && prod.product_id ? prod.product_id : 'Not available';
    if (resBatchNumber) resBatchNumber.textContent = batch && batch.batch_number ? batch.batch_number : 'Not available';
    if (resQrIdentifier) resQrIdentifier.textContent = batch && batch.qr_identifier ? batch.qr_identifier : (cleanCode || 'Not available');
    if (resManufacturer) resManufacturer.textContent = prod && prod.manufacturer ? prod.manufacturer : 'Not available';

    // Allergens
    if (resAllergensContainer) {
      resAllergensContainer.innerHTML = '';
      if (prod && prod.declared_allergens && prod.declared_allergens.length > 0) {
        prod.declared_allergens.forEach((alg) => {
          const tag = document.createElement('span');
          tag.className = 'tag-pill allergen';
          tag.textContent = `⚠️ ${alg}`;
          resAllergensContainer.appendChild(tag);
        });
      } else {
        resAllergensContainer.innerHTML = `<span style="font-size: 0.85rem; color: var(--text-muted);">${isSuccess ? 'None declared' : 'Not available'}</span>`;
      }
    }

    // Ingredients
    if (resIngredientsContainer) {
      resIngredientsContainer.innerHTML = '';
      if (prod && prod.ingredients && prod.ingredients.length > 0) {
        prod.ingredients.forEach((ing) => {
          const tag = document.createElement('span');
          tag.className = 'tag-pill';
          tag.textContent = ing;
          resIngredientsContainer.appendChild(tag);
        });
      } else {
        resIngredientsContainer.innerHTML = `<span style="font-size: 0.85rem; color: var(--text-muted);">Not available</span>`;
      }
    }

    // 3. Expiry Assessment Integration
    const exp = isSuccess ? data.expiry_assessment : null;
    if (exp && exp.state) {
      if (resExpiryBadge) {
        resExpiryBadge.textContent = exp.state;
        if (exp.state === 'NOT_EXPIRED') {
          resExpiryBadge.className = 'badge badge-compliant';
        } else if (exp.state === 'EXPIRED') {
          resExpiryBadge.className = 'badge badge-non-compliant';
        } else {
          resExpiryBadge.className = 'badge badge-warning';
        }
      }

      if (resMfgDate) resMfgDate.textContent = (batch && batch.manufacturing_date) || exp.mfg_date || 'Not declared';
      if (resExpiryDecl) resExpiryDecl.textContent = (batch && batch.expiry_declaration) || exp.extracted_text || 'Not declared';
      if (resParsedDate) resParsedDate.textContent = exp.parsed_date || exp.best_before_duration || 'Inconclusive / N/A';
      if (resExpiryExplanation) resExpiryExplanation.textContent = exp.explanation || 'Expiry evaluation completed.';
    } else {
      if (resExpiryBadge) {
        resExpiryBadge.textContent = isSuccess ? 'INCONCLUSIVE' : 'NOT_AVAILABLE';
        resExpiryBadge.className = 'badge badge-neutral';
      }
      if (resMfgDate) resMfgDate.textContent = 'Not available';
      if (resExpiryDecl) resExpiryDecl.textContent = 'Not available';
      if (resParsedDate) resParsedDate.textContent = 'Not available';
      if (resExpiryExplanation) {
        resExpiryExplanation.textContent = isSuccess
          ? 'No reliable date declarations available in registered batch record.'
          : 'No date assessment available for unregistered identifier.';
      }
    }

    // Verified Timestamp and Provenance
    if (resDataSource) resDataSource.textContent = isSuccess ? (data.data_source || 'SIMULATED DEMO DATA') : 'SYSTEM';
    if (resVerifiedAtText) resVerifiedAtText.textContent = data.verified_at ? new Date(data.verified_at).toLocaleString() : new Date().toLocaleString();

    // Prepare Complaint Modal bindings
    if (cmpProductId) cmpProductId.value = (prod && prod.product_id) || '';
    if (cmpBatchId) cmpBatchId.value = (batch && batch.batch_id) || '';
  }

  function renderVerificationError(errorMessage, cleanCode) {
    if (resultStatusBanner) resultStatusBanner.className = 'result-status-banner UNKNOWN_CODE';
    if (resultStatusBadge) {
      resultStatusBadge.className = 'badge badge-non-compliant';
      resultStatusBadge.textContent = 'Lookup Failed';
    }
    if (resultBannerIcon) resultBannerIcon.textContent = '⚠️';
    if (resultBannerTitle) resultBannerTitle.textContent = 'Connection or System Lookup Failure';
    if (resultBannerMessage) resultBannerMessage.textContent = `Could not complete registry verification: ${errorMessage}. Please check your connection or retry.`;

    if (resProductName) resProductName.textContent = 'Unavailable';
    if (resBrand) resBrand.textContent = 'Unavailable';
    if (resCategory) resCategory.textContent = 'Unavailable';
    if (resProductId) resProductId.textContent = 'Unavailable';
    if (resBatchNumber) resBatchNumber.textContent = 'Unavailable';
    if (resQrIdentifier) resQrIdentifier.textContent = cleanCode || (manualCodeInput ? manualCodeInput.value.trim().toUpperCase() : '');
    if (resManufacturer) resManufacturer.textContent = 'Unavailable';
    if (resAllergensContainer) resAllergensContainer.innerHTML = '<span style="color: var(--text-muted); font-size: 0.85rem;">Unavailable</span>';
    if (resIngredientsContainer) resIngredientsContainer.innerHTML = '<span style="color: var(--text-muted); font-size: 0.85rem;">Unavailable</span>';
    if (resExpiryBadge) {
      resExpiryBadge.textContent = 'UNAVAILABLE';
      resExpiryBadge.className = 'badge badge-neutral';
    }
    if (resExpiryExplanation) resExpiryExplanation.textContent = 'Backend verification service could not be reached.';
    if (resVerifiedAtText) resVerifiedAtText.textContent = new Date().toLocaleString();
  }

  if (btnRetryVerification) {
    btnRetryVerification.addEventListener('click', () => {
      if (manualCodeInput) {
        manualCodeInput.focus();
        manualCodeInput.select();
        manualCodeInput.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    });
  }

  // =========================================================================
  // COMPLAINT MODAL (PHASE 9 PROTOTYPE INTEGRATION POINT)
  // =========================================================================

  if (btnOpenComplaintModal && complaintModal) {
    btnOpenComplaintModal.addEventListener('click', () => {
      if (complaintFeedbackBox) {
        complaintFeedbackBox.style.display = 'none';
        complaintFeedbackBox.textContent = '';
      }
      complaintModal.style.display = 'flex';
    });
  }

  if (btnCloseComplaintModal && complaintModal) {
    btnCloseComplaintModal.addEventListener('click', () => {
      complaintModal.style.display = 'none';
    });
  }

  if (btnCancelComplaint && complaintModal) {
    btnCancelComplaint.addEventListener('click', () => {
      complaintModal.style.display = 'none';
    });
  }

  if (complaintModal) {
    complaintModal.addEventListener('click', (e) => {
      if (e.target === complaintModal) {
        complaintModal.style.display = 'none';
      }
    });
  }

  if (complaintForm) {
    complaintForm.addEventListener('submit', async (e) => {
      e.preventDefault();

      const payload = {
        product_id: (cmpProductId && cmpProductId.value) || null,
        batch_id: (cmpBatchId && cmpBatchId.value) || null,
        qr_identifier: (manualCodeInput && manualCodeInput.value.trim()) || null,
        category: cmpCategory ? cmpCategory.value : 'OTHER',
        description: cmpDescription ? cmpDescription.value.trim() : '',
        consumer_contact: (cmpContact && cmpContact.value.trim()) || null,
      };

      if (!payload.description) {
        alert('Please describe your product concern.');
        return;
      }

      try {
        const res = await fetch(`${apiBase}/api/v1/complaints`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });

        if (!res.ok) throw new Error('Failed to record prototype grievance');
        const data = await res.json();

        if (complaintFeedbackBox) {
          complaintFeedbackBox.style.display = 'block';
          complaintFeedbackBox.style.background = '#f0fdf4';
          complaintFeedbackBox.style.color = '#14532d';
          complaintFeedbackBox.style.border = '1px solid #bbf7d0';
          complaintFeedbackBox.innerHTML = `
            <strong>Intake Recorded (Prototype):</strong>
            <p style="margin-top: 0.25rem;">${data.message}</p>
            <div style="font-size: 0.725rem; color: #166534; margin-top: 0.35rem;">
              Status: <code>${data.status}</code> (Demonstration mode: not routed to official external agencies).
            </div>
          `;
        }

        complaintForm.reset();
        if (cmpProductId) cmpProductId.value = payload.product_id || '';
        if (cmpBatchId) cmpBatchId.value = payload.batch_id || '';
      } catch (err) {
        if (complaintFeedbackBox) {
          complaintFeedbackBox.style.display = 'block';
          complaintFeedbackBox.style.background = '#fef2f2';
          complaintFeedbackBox.style.color = '#991b1b';
          complaintFeedbackBox.style.border = '1px solid #fecdd3';
          complaintFeedbackBox.textContent = `Could not submit: ${err.message}`;
        }
      }
    });
  }

  // =========================================================================
  // URL PARAMETER AUTO-VERIFICATION & INITIALIZATION
  // =========================================================================

  function checkUrlParams() {
    const urlParams = new URLSearchParams(window.location.search);
    const hasParam = urlParams.has('token') || urlParams.has('code') || urlParams.has('id');

    if (hasParam) {
      const rawParam = urlParams.get('token') ?? urlParams.get('code') ?? urlParams.get('id');
      const cleanToken = extractTokenFromInput(rawParam);

      if (!cleanToken) {
        // Query param exists but is empty (e.g. ?token=) -> show clear error state without fabricating data
        renderMissingTokenError('The verification link does not contain a product token. Please scan a complete QR code or enter an identifier.');
      } else {
        if (manualCodeInput) manualCodeInput.value = cleanToken;
        document.querySelectorAll('.food-chip').forEach((chip) => {
          if (chip.getAttribute('data-code') === cleanToken) {
            chip.classList.add('active');
          } else {
            chip.classList.remove('active');
          }
        });
        verifyIdentifier(cleanToken);
      }
    } else {
      // Direct navigation to verify.html without query parameters
      // Ready for user entry/scan without fabricating product data
      if (manualCodeInput) manualCodeInput.value = '';
      if (verificationResultsCard) verificationResultsCard.style.display = 'none';
      document.querySelectorAll('.food-chip').forEach((c) => c.classList.remove('active'));
    }
  }

  // Initial Load
  loadDemoBatches();
  checkUrlParams();

})();
