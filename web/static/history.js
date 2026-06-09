// ── History Page Script ─────────────────────────────────────────────────────

let allTasks = [];
let filteredTasks = [];

// ── Load ────────────────────────────────────────────────────────────────────
async function loadHistory() {
    const list = document.getElementById('taskList');
    list.innerHTML = '<p class="text-sm text-gray-400 text-center py-8">⏳ 加载中...</p>';

    try {
        const resp = await fetch('/api/tasks');
        const data = await resp.json();
        allTasks = data.tasks || [];
        applyFilter();
    } catch (e) {
        list.innerHTML = `<p class="text-sm text-red-400 text-center py-8">❌ 加载失败: ${e.message}</p>`;
    }
}

function applyFilter() {
    const search = (document.getElementById('searchInput').value || '').toLowerCase();
    const status = document.getElementById('statusFilter').value;

    filteredTasks = allTasks.filter(t => {
        if (search && !(t.url || '').toLowerCase().includes(search)
            && !(t.page_type || '').toLowerCase().includes(search)) {
            return false;
        }
        if (status && t.status !== status) return false;
        return true;
    });

    renderStats();
    renderList();
}

function refreshHistory() {
    document.getElementById('searchInput').value = '';
    document.getElementById('statusFilter').value = '';
    loadHistory();
}

// ── Stats ────────────────────────────────────────────────────────────────────
function renderStats() {
    const bar = document.getElementById('statsBar');
    const total = allTasks.length;
    const completed = allTasks.filter(t => t.status === 'completed').length;
    const failed = allTasks.filter(t => t.status === 'failed').length;
    const totalVideos = allTasks.reduce((s, t) => s + (t.videos_found || 0), 0);

    bar.innerHTML = `
        <div class="bg-white rounded-xl shadow-sm border border-gray-100 p-4 text-center">
            <div class="text-2xl font-bold text-gray-800">${total}</div>
            <div class="text-xs text-gray-500">总任务</div>
        </div>
        <div class="bg-white rounded-xl shadow-sm border border-gray-100 p-4 text-center">
            <div class="text-2xl font-bold text-green-600">${completed}</div>
            <div class="text-xs text-gray-500">已完成</div>
        </div>
        <div class="bg-white rounded-xl shadow-sm border border-gray-100 p-4 text-center">
            <div class="text-2xl font-bold text-red-500">${failed}</div>
            <div class="text-xs text-gray-500">失败</div>
        </div>
        <div class="bg-white rounded-xl shadow-sm border border-gray-100 p-4 text-center">
            <div class="text-2xl font-bold text-pink-600">${totalVideos}</div>
            <div class="text-xs text-gray-500">总视频</div>
        </div>`;
}

// ── Task List ────────────────────────────────────────────────────────────────
function renderList() {
    const list = document.getElementById('taskList');
    if (filteredTasks.length === 0) {
        list.innerHTML = '<p class="text-sm text-gray-400 text-center py-8">📭 暂无匹配的历史任务</p>';
        return;
    }

    const colors = {
        pending: 'text-gray-500 bg-gray-100',
        listing: 'text-blue-600 bg-blue-50',
        selecting: 'text-indigo-600 bg-indigo-50',
        downloading: 'text-amber-600 bg-amber-50',
        completed: 'text-green-600 bg-green-50',
        failed: 'text-red-600 bg-red-50',
    };

    const typeIcons = {
        SINGLE_VIDEO: '🎬 单视频',
        USER_PROFILE: '👤 用户主页',
        SEARCH: '🔍 搜索',
        TOPIC: '#️⃣ 话题',
        MUSIC: '🎵 音乐',
    };

    list.innerHTML = filteredTasks.map(t => {
        const elapsed = t.elapsed ? `${t.elapsed.toFixed(1)}s` : '';
        const created = t.created_at ? new Date(t.created_at * 1000).toLocaleString('zh-CN') : '';
        const colorClass = colors[t.status] || 'text-gray-500 bg-gray-100';
        const typeLabel = typeIcons[t.page_type] || t.page_type || '未知';

        return `
        <div class="bg-white rounded-xl shadow-sm border border-gray-100 p-4 fade-in hover:shadow-md transition">
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-3">
                <div class="flex items-center gap-2 min-w-0">
                    <span class="text-xs font-medium ${colorClass} px-2 py-0.5 rounded-full whitespace-nowrap">${t.status}</span>
                    <span class="text-xs text-gray-400 whitespace-nowrap">${typeLabel}</span>
                    ${elapsed ? `<span class="text-xs text-gray-400">⏱ ${elapsed}</span>` : ''}
                </div>
                <span class="text-xs text-gray-400">${created}</span>
            </div>

            <div class="mb-2">
                <div class="text-sm font-medium text-gray-700 line-clamp-1 font-mono break-all" title="${t.url}">${t.url}</div>
            </div>

            <div class="flex items-center gap-3 text-xs text-gray-500 mb-3">
                <span>📊 发现 <b class="text-gray-700">${t.videos_found || 0}</b></span>
                ${t.videos_downloaded ? `<span>✅ 下载 <b class="text-green-600">${t.videos_downloaded}</b></span>` : ''}
                ${t.videos_failed ? `<span>❌ 失败 <b class="text-red-500">${t.videos_failed}</b></span>` : ''}
            </div>

            ${t.error ? `<div class="mb-2 text-xs text-red-500 bg-red-50 rounded-lg p-2">⚠️ ${t.error.substring(0, 200)}</div>` : ''}

            <div class="flex flex-wrap gap-2">
                ${t.task_id ? `
                    <button onclick="reparseTask('${encodeURIComponent(t.url || '')}')"
                            class="px-3 py-1.5 bg-gray-100 hover:bg-gray-200 text-gray-600 rounded-lg text-xs font-medium transition">
                        🔄 重新解析
                    </button>
                    <button onclick="cancelToHome()"
                            class="px-3 py-1.5 bg-gray-100 hover:bg-gray-200 text-gray-600 rounded-lg text-xs font-medium transition">
                        取消
                    </button>
                    <a href="/?task=${t.task_id}" class="px-3 py-1.5 bg-blue-50 hover:bg-blue-100 text-blue-600 rounded-lg text-xs font-medium transition">
                        📋 查看详情
                    </a>
                ` : ''}
            </div>
        </div>`;
    }).join('');
}

function escapeHtml(str) {
    return (str || '').replace(/'/g, "\\'").replace(/"/g, '&quot;');
}

function reparseTask(url) {
    window.location.href = `/?url=${url}`;
}

function cancelToHome() {
    window.location.href = '/';
}

// ── Init ──────────────────────────────────────────────────────────────────────
loadHistory();
