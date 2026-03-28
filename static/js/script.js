(function() {
    'use strict';
    
    // === STATE ===
    let selectedStyle = 'photorealistic';
    let allDishes = [];
    let activeCategory = 'all';
    
    // === DOM REFS ===
    const uploadZone = document.getElementById('uploadZone');
    const fileInput = document.getElementById('menuUpload');
    const loadingState = document.getElementById('loadingState');
    const loadingText = document.getElementById('loadingText');
    const progressBar = document.getElementById('progressBar');
    const categoryTabs = document.getElementById('categoryTabs');
    const resultsGrid = document.getElementById('resultsGrid');
    const errorState = document.getElementById('errorState');
    const errorText = document.getElementById('errorText');
    
    // === API KEY GATE ===
    const FREE_USED_KEY = 'mv_free_used';
    const USER_KEY_STORE = 'mv_api_key';

    const apiKeyOverlay = document.getElementById('apiKeyOverlay');
    const apiKeyInput   = document.getElementById('apiKeyInput');
    const apiKeyError   = document.getElementById('apiKeyError');
    const apiKeySubmit  = document.getElementById('apiKeySubmit');
    const apiKeyCancel  = document.getElementById('apiKeyCancel');
    const keyBadge      = document.getElementById('keyBadge');
    const keyBadgeChange = document.getElementById('keyBadgeChange');

    function getUserKey() { return localStorage.getItem(USER_KEY_STORE) || ''; }

    function geminiHeaders() {
        const k = getUserKey();
        return k ? { 'X-Gemini-Key': k } : {};
    }

    function refreshKeyBadge() {
        keyBadge.style.display = getUserKey() ? 'flex' : 'none';
    }

    refreshKeyBadge();

    function showApiKeyModal(onSuccess) {
        apiKeyInput.value = getUserKey();
        apiKeyError.style.display = 'none';
        apiKeyOverlay.style.display = 'flex';
        apiKeyInput.focus();

        function cleanup() {
            apiKeyOverlay.style.display = 'none';
            apiKeySubmit.removeEventListener('click', onSave);
            apiKeyCancel.removeEventListener('click', onCancel);
        }

        function onSave() {
            const val = apiKeyInput.value.trim();
            if (!val) {
                apiKeyError.textContent = 'Please paste your API key.';
                apiKeyError.style.display = 'block';
                return;
            }
            localStorage.setItem(USER_KEY_STORE, val);
            refreshKeyBadge();
            cleanup();
            onSuccess();
        }

        function onCancel() { cleanup(); }

        apiKeySubmit.addEventListener('click', onSave);
        apiKeyCancel.addEventListener('click', onCancel);
        apiKeyInput.onkeydown = (e) => { if (e.key === 'Enter') onSave(); };
    }

    keyBadgeChange.addEventListener('click', () => {
        showApiKeyModal(() => {});
    });

    function checkGateAndRun(file) {
        const freeUsed = localStorage.getItem(FREE_USED_KEY);
        const hasKey = !!getUserKey();
        if (freeUsed && !hasKey) {
            showApiKeyModal(() => processFile(file));
        } else {
            processFile(file);
        }
    }

    // === DEMO ===
    const demoBtn = document.getElementById('demoBtn');
    const demoPanel = document.getElementById('demoPanel');
    const demoClose = document.getElementById('demoClose');
    const demoGrid = document.getElementById('demoGrid');
    let demoLoaded = false;

    demoBtn.addEventListener('click', async () => {
        if (demoPanel.style.display !== 'none') {
            demoPanel.style.display = 'none';
            return;
        }
        demoPanel.style.display = 'block';
        if (demoLoaded) return;

        const data = await fetch('/demo').then(r => r.json());
        demoGrid.innerHTML = '';
        data.dishes.forEach((dish, i) => {
            const card = document.createElement('div');
            card.className = 'demo-card';
            card.style.animationDelay = `${i * 0.04}s`;
            card.innerHTML = `
                <img class="demo-card-img" src="${dish.image_url}" alt="${escapeHtml(dish.name)}" loading="lazy">
                <div class="demo-card-name">${escapeHtml(dish.name)}</div>
            `;
            demoGrid.appendChild(card);
        });
        demoLoaded = true;
    });

    demoClose.addEventListener('click', () => {
        demoPanel.style.display = 'none';
    });

    // === STYLE SELECTOR ===
    document.querySelectorAll('.style-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('.style-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            selectedStyle = btn.dataset.style;
        });
    });
    
    // === UPLOAD HANDLING ===
    uploadZone.addEventListener('click', () => fileInput.click());
    
    uploadZone.addEventListener('dragover', (e) => {
        e.preventDefault();
        uploadZone.classList.add('dragover');
    });
    
    uploadZone.addEventListener('dragleave', () => {
        uploadZone.classList.remove('dragover');
    });
    
    uploadZone.addEventListener('drop', (e) => {
        e.preventDefault();
        uploadZone.classList.remove('dragover');
        if (e.dataTransfer.files.length) {
            checkGateAndRun(e.dataTransfer.files[0]);
        }
    });

    fileInput.addEventListener('change', () => {
        if (fileInput.files.length) {
            checkGateAndRun(fileInput.files[0]);
        }
    });
    
    // === MAIN PIPELINE ===
    async function processFile(file) {
        // Validate
        if (!file.type.startsWith('image/')) {
            showError('Please upload an image file.');
            return;
        }
        if (file.size > 20 * 1024 * 1024) {
            showError('File too large. Please use an image under 20MB.');
            return;
        }
        
        // Reset UI
        resultsGrid.innerHTML = '';
        categoryTabs.style.display = 'none';
        errorState.style.display = 'none';
        showLoading('Analyzing menu...');
        updateProgress(10);
        
        try {
            // Step 1: Parse menu
            const formData = new FormData();
            formData.append('image', file);
            
            const parseResp = await fetch('/upload', { method: 'POST', body: formData, headers: geminiHeaders() });
            const parseData = await parseResp.json();

            if (!parseResp.ok || parseData.error) {
                throw new Error(parseData.error || 'Failed to analyze menu');
            }

            // Mark free use consumed after first successful parse
            localStorage.setItem(FREE_USED_KEY, '1');

            allDishes = parseData.dishes;
            if (!allDishes.length) {
                throw new Error('No dishes found in this image. Try a clearer menu photo.');
            }
            
            updateProgress(30);
            showLoading(`Found ${allDishes.length} dishes. Generating images...`);
            
            // Step 2: Build category tabs
            buildCategoryTabs(allDishes);
            
            // Step 3: Create skeleton cards, then fill with images
            allDishes.forEach((dish, i) => {
                const card = createSkeletonCard(dish, i);
                resultsGrid.appendChild(card);
            });
            
            // Step 4: Fetch images with stagger
            for (let i = 0; i < allDishes.length; i++) {
                const dish = allDishes[i];
                const progress = 30 + ((i + 1) / allDishes.length) * 65;
                updateProgress(progress);
                showLoading(`Generating image ${i + 1}/${allDishes.length}: ${dish.name}`);
                
                try {
                    const imgResp = await fetch(
                        `/dish-image?dish=${encodeURIComponent(dish.name)}` +
                        `&description=${encodeURIComponent(dish.description || '')}` +
                        `&style=${encodeURIComponent(selectedStyle)}`,
                        { headers: geminiHeaders() }
                    );
                    const imgData = await imgResp.json();
                    
                    if (imgData.image_url) {
                        fillCardImage(i, imgData.image_url);
                    }
                } catch (err) {
                    console.warn(`Failed to get image for ${dish.name}:`, err);
                }
                
                // Small delay between requests
                if (i < allDishes.length - 1) {
                    await sleep(300);
                }
            }
            
            updateProgress(100);
            hideLoading();
            
        } catch (err) {
            hideLoading();
            showError(err.message);
        }
    }
    
    // === CARD CREATION ===
    function createSkeletonCard(dish, index) {
        const card = document.createElement('div');
        card.className = 'food-card';
        card.dataset.category = dish.category || 'other';
        card.style.animationDelay = `${index * 0.05}s`;
        
        const dietary = (dish.dietary || [])
            .map(d => `<span class="badge-dietary">${d}</span>`)
            .join('');
        
        card.innerHTML = `
            <div class="food-card-img-container">
                <div class="food-card-img loading" id="card-img-${index}"></div>
            </div>
            <div class="food-card-body">
                <h3 class="food-card-name">${escapeHtml(dish.name)}</h3>
                <div class="food-card-meta">
                    <span class="badge-category badge-${dish.category || 'other'}">${dish.category || 'other'}</span>
                    ${dish.price ? `<span class="food-card-price">${escapeHtml(dish.price)}</span>` : ''}
                    ${dietary}
                </div>
            </div>
        `;
        
        return card;
    }
    
    function fillCardImage(index, imageUrl) {
        const container = document.getElementById(`card-img-${index}`);
        if (!container) return;
        
        const img = document.createElement('img');
        img.className = 'food-card-img';
        img.alt = allDishes[index]?.name || 'Dish';
        img.onload = () => {
            container.replaceWith(img);
        };
        
        img.onerror = () => {
            container.classList.remove('loading');
            container.style.background = '#f3f4f6';
            container.innerHTML = '<span style="position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);color:#9ca3af;font-size:2rem;">🍽️</span>';
        };
        
        img.src = imageUrl;
    }
    
    // === CATEGORY TABS ===
    function buildCategoryTabs(dishes) {
        const categories = ['all', ...new Set(dishes.map(d => d.category || 'other'))];
        
        categoryTabs.innerHTML = categories.map(cat => {
            const count = cat === 'all' ? dishes.length : dishes.filter(d => (d.category || 'other') === cat).length;
            const label = cat.charAt(0).toUpperCase() + cat.slice(1);
            return `<button class="category-tab ${cat === 'all' ? 'active' : ''}" data-category="${cat}">${label} (${count})</button>`;
        }).join('');
        
        categoryTabs.style.display = 'flex';
        
        categoryTabs.querySelectorAll('.category-tab').forEach(tab => {
            tab.addEventListener('click', () => {
                categoryTabs.querySelectorAll('.category-tab').forEach(t => t.classList.remove('active'));
                tab.classList.add('active');
                filterByCategory(tab.dataset.category);
            });
        });
    }
    
    function filterByCategory(category) {
        activeCategory = category;
        document.querySelectorAll('.food-card').forEach(card => {
            if (category === 'all' || card.dataset.category === category) {
                card.style.display = '';
                card.style.animation = 'cardIn 0.3s ease forwards';
            } else {
                card.style.display = 'none';
            }
        });
    }
    
    // === UI HELPERS ===
    function showLoading(text) {
        loadingState.style.display = 'block';
        loadingText.textContent = text;
    }
    
    function hideLoading() {
        loadingState.style.display = 'none';
    }
    
    function updateProgress(pct) {
        progressBar.style.width = `${Math.min(pct, 100)}%`;
    }
    
    function showError(msg) {
        errorState.style.display = 'block';
        errorText.textContent = msg;
    }
    
    function escapeHtml(str) {
        const div = document.createElement('div');
        div.textContent = str;
        return div.innerHTML;
    }
    
    function sleep(ms) {
        return new Promise(r => setTimeout(r, ms));
    }
    
})();