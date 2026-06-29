const state = {
    userId: '',
    anonymous: true,
    genres: new Set(),
    tags: new Set(),
    titleMap: {},
    pendingRequest: null
};

function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>'"]/g, ch => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;'
    }[ch]));
}

function trTitle(title) {
    return state.titleMap[title] || title;
}

async function enrichTitleMap(titles) {
    const missing = titles.filter(t => t && !state.titleMap[t]);
    if (missing.length === 0) return;
    const chunkSize = 100;
    for (let i = 0; i < missing.length; i += chunkSize) {
        const chunk = missing.slice(i, i + chunkSize);
        try {
            const res = await fetch('/api/batch_translate_titles?titles=' + encodeURIComponent(chunk.join('|')));
            const json = await res.json();
            if (json.code === 200 && json.data) {
                for (const [key, value] of Object.entries(json.data)) {
                    if (value) {
                        state.titleMap[key] = value;
                    }
                }
            }
        } catch (_) {}
    }
}

async function loadTitleMap() {
    try {
        const res = await fetch('/static/title_map.json');
        state.titleMap = await res.json();
    } catch (_) {
        state.titleMap = {};
    }
}

function renderChips(containerId, values, selectedSet) {
    const box = document.getElementById(containerId);
    box.innerHTML = values.map(value => {
        const active = selectedSet.has(value) ? ' active' : '';
        return `<span class="chip${active}" data-value="${escapeHtml(value)}">${escapeHtml(value)}</span>`;
    }).join('');
    box.querySelectorAll('.chip').forEach(chip => {
        chip.addEventListener('click', () => {
            const value = chip.dataset.value;
            if (selectedSet.has(value)) selectedSet.delete(value);
            else selectedSet.add(value);
            chip.classList.toggle('active');
            loadRecommendations();
        });
    });
}

async function loadOptions() {
    const defaults = {
        genres: ['动作', '冒险', '喜剧', '剧情', '科幻', '爱情', '悬疑', '惊悚'],
        tags: ['科幻', '时空旅行', '太空', '超级英雄', '反转结局', '心理', '友谊', '经典', '黑暗', '搞笑', '爱情', '改编自书籍']
    };
    try {
        const res = await fetch('/api/recommend/options');
        const json = await res.json();
        const data = json.code === 200 ? json.data : defaults;
        renderChips('genre-options', data.genres || defaults.genres, state.genres);
        renderChips('tag-options', data.tags || defaults.tags, state.tags);
    } catch (_) {
        renderChips('genre-options', defaults.genres, state.genres);
    }
}

async function loadQuickUsers() {
    const select = document.getElementById('quick-user-select');
    try {
        const res = await fetch('/api/quick_users');
        const json = await res.json();
        if (json.code === 200 && json.data.users) {
            json.data.users.forEach(u => {
                const opt = document.createElement('option');
                opt.value = u.id;
                opt.textContent = u.label;
                select.appendChild(opt);
            });
        }
    } catch (_) {}
}

function buildQuery() {
    const params = new URLSearchParams();
    params.set('top_n', '10');
    if (!state.anonymous && state.userId) params.set('user_id', state.userId);
    if (state.genres.size) params.set('genres', Array.from(state.genres).join(','));
    if (state.tags.size) params.set('tags', Array.from(state.tags).join(','));
    return params.toString();
}

function renderWeights(weights) {
    const labels = { als: 'ALS 协同过滤', type: '类型匹配', tag: '标签匹配', hot: '热门质量兜底' };
    document.getElementById('weight-box').innerHTML = Object.entries(weights || {}).map(([key, value]) => `
        <div class="bar-row">
            <div class="bar-label"><span>${labels[key] || key}</span><span>${Math.round(value * 100)}%</span></div>
            <div class="bar-track"><div class="bar-fill" style="width:${Math.round(value * 100)}%"></div></div>
        </div>
    `).join('');
}

function renderProfile(profile) {
    const box = document.getElementById('profile-box');
    if (!profile) {
        box.innerHTML = '暂无历史画像。系统将依据热门度、类型和标签进行冷启动推荐。';
        return;
    }
    box.innerHTML = `
        <strong>用户画像</strong><br>
        用户ID：${escapeHtml(profile.userId)}<br>
        历史评分数：${escapeHtml(profile.rating_count)}<br>
        平均评分：${escapeHtml(profile.avg_rating)}<br>
        偏好类型：${escapeHtml((profile.preferred_genres || []).slice(0, 8).join('、') || '暂无')}<br>
        偏好标签：${escapeHtml((profile.preferred_tags || []).slice(0, 8).join('、') || '暂无')}
    `;
}

function renderSources(stats) {
    const total = stats?.unique ?? Object.values(stats || {}).reduce((sum, val) => sum + Number(val || 0), 0);
    document.getElementById('candidate-count').textContent = total;
    document.getElementById('source-box').innerHTML = `
        ALS召回：${escapeHtml(stats?.als || 0)} 部<br>
        类型/标签内容召回：${escapeHtml(stats?.content || 0)} 部<br>
        热门兜底召回：${escapeHtml(stats?.hot || 0)} 部
    `;
}

function renderMovies(movies) {
    const list = document.getElementById('movie-list');
    if (!movies || !movies.length) {
        list.innerHTML = '<div class="empty">暂无推荐结果，请检查数据库 rec_ 表或先运行离线推荐脚本。</div>';
        return;
    }
    list.innerHTML = movies.map(movie => {
        const title = trTitle(movie.title);
        const tags = (movie.tags || []).filter(t => t).slice(0, 5).map(tag => `<span class="badge">${escapeHtml(tag)}</span>`).join('');
        const genres = (movie.genres || []).filter(g => g).slice(0, 5).map(genre => `<span class="badge">${escapeHtml(genre)}</span>`).join('');
        const c = movie.contributions || {};
        return `
            <article class="movie-card">
                <div>
                    <div class="movie-title">#${escapeHtml(movie.rank)} ${escapeHtml(title)}</div>
                    <div class="meta">原片名：${escapeHtml(movie.title)} · 平均分 <span class="score">${escapeHtml(movie.avg_rating)}</span> · ${escapeHtml(movie.rating_count)} 次评分 · 推荐分 <span class="score">${escapeHtml(movie.score)}</span></div>
                    <div class="badges">${genres || '<span class="badge">类型未知</span>'}${tags}</div>
                    <div class="reason">推荐理由：${escapeHtml(movie.reason)}</div>
                    <div class="reason">贡献：ALS ${escapeHtml(c.als || 0)} / 类型 ${escapeHtml(c.type || 0)} / 标签 ${escapeHtml(c.tag || 0)} / 热门 ${escapeHtml(c.hot || 0)}</div>
                </div>
            </article>
        `;
    }).join('');
}

async function loadRecommendations() {
    if (state.pendingRequest) {
        state.pendingRequest.abort();
    }

    const list = document.getElementById('movie-list');
    list.innerHTML = '<div class="empty">正在生成推荐...</div>';

    const controller = new AbortController();
    state.pendingRequest = controller;

    try {
        const res = await fetch(`/api/recommend?${buildQuery()}`, {
            signal: controller.signal
        });
        const json = await res.json();
        if (json.code !== 200) throw new Error(json.message || '推荐接口异常');
        const data = json.data;
        document.getElementById('state-label').textContent = data.state.label;
        document.getElementById('als-label').textContent = data.state.uses_als ? '使用' : '不使用';
        document.getElementById('state-desc').textContent = data.state.description;
        renderProfile(data.profile);
        renderWeights(data.weights);
        renderSources(data.candidate_stats);
        const titles = (data.recommendations || []).map(m => m.title);
        await enrichTitleMap(titles);
        renderMovies(data.recommendations);
    } catch (err) {
        if (err.name === 'AbortError') {
            return;
        }
        document.getElementById('state-label').textContent = '-';
        document.getElementById('als-label').textContent = '-';
        list.innerHTML = `<div class="empty">推荐加载失败：${escapeHtml(err.message)}</div>`;
    } finally {
        state.pendingRequest = null;
    }
}

function bindEvents() {
    document.getElementById('login-btn').addEventListener('click', () => {
        state.userId = document.getElementById('user-id').value.trim();
        state.anonymous = !state.userId;
        loadRecommendations();
    });
    document.getElementById('anonymous-btn').addEventListener('click', () => {
        state.userId = '';
        state.anonymous = true;
        document.getElementById('user-id').value = '';
        loadRecommendations();
    });
    document.getElementById('refresh-btn').addEventListener('click', loadRecommendations);
    document.getElementById('user-id').addEventListener('keydown', event => {
        if (event.key === 'Enter') document.getElementById('login-btn').click();
    });
    document.getElementById('quick-user-select').addEventListener('change', function() {
        if (this.value) {
            document.getElementById('user-id').value = this.value;
            state.userId = this.value;
            state.anonymous = false;
            this.disabled = true;
            this.style.opacity = '0.6';
            loadRecommendations();
        }
    });
    const _origRender = renderMovies;
    renderMovies = function(movies) {
        const sel = document.getElementById('quick-user-select');
        if (sel) { sel.disabled = false; sel.style.opacity = '1'; }
        _origRender(movies);
    };
}

async function init() {
    bindEvents();
    await Promise.all([loadTitleMap(), loadOptions()]);
    loadQuickUsers();
    loadRecommendations();
}

init();
