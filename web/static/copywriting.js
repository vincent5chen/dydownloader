// ── Copywriting Page ──────────────────────────────────────────────────────

let cwPage = 1;
let cwTotalPages = 1;
const cwPageSize = 20;

// ── Upload ────────────────────────────────────────────────────────────────
async function uploadVideo(event) {
    event.preventDefault();
    const file = document.getElementById('videoFile').files[0];
    if (!file) return;

    const btn = document.getElementById('uploadBtn');
    const status = document.getElementById('uploadStatus');
    btn.disabled = true;
    btn.textContent = '⏳ 上传中...';
    status.classList.remove('hidden');
    status.innerHTML = '<div class="flex items-center gap-2 text-blue-600"><div class="animate-spin rounded-full h-5 w-5 border-2 border-blue-200 border-t-blue-500"></div> 正在提取文案，大文件可能需要几分钟...</div>';

    const formData = new FormData();
    formData.append('file', file);

    try {
        const resp = await fetch('/api/copywriting/upload', { method: 'POST', body: formData });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || '上传失败');

        status.innerHTML = `
            <div class="bg-green-50 rounded-xl p-4 border border-green-200">
                <p class="text-sm text-green-700 mb-2">✅ 提取完成</p>
                <pre class="text-sm text-gray-700 whitespace-pre-wrap max-h-60 overflow-y-auto bg-white rounded-lg p-3 border border-green-100">${escapeHtml(data.ocr_text || data.asr_text || '未提取到文案')}</pre>
                <button onclick="copyText(this)" data-text="${escapeAttr(data.ocr_text || '')}\\n\\n${escapeAttr(data.asr_text || '')}"
                        class="mt-2 px-4 py-1.5 bg-green-500 hover:bg-green-600 text-white text-sm rounded-lg transition">📋 复制</button>
            </div>`;
        loadVideoList();
    } catch (e) {
        status.innerHTML = `<div class="bg-red-50 rounded-xl p-3 border border-red-200 text-sm text-red-600">❌ ${e.message}</div>`;
    } finally {
        btn.disabled = false;
        btn.textContent = '🔍 提取文案';
    }
}

// ── Helpers ────────────────────────────────────────────────────────────────
function formatNum(n) {
    if (typeof n === 'string') return n;           // already formatted ("未知" or "123")
    return n ? Number(n).toLocaleString() : '0';
}

// ── Video List ────────────────────────────────────────────────────────────
async function loadVideoList(page = 1) {
    cwPage = page;
    const list = document.getElementById('videoList');
    list.innerHTML = '<p class="text-sm text-gray-400 text-center py-8">⏳ 加载中...</p>';

    try {
        const resp = await fetch(`/api/copywriting/videos?page=${page}&size=${cwPageSize}`);
        const data = await resp.json();
        if (!data.videos || data.videos.length === 0) {
            list.innerHTML = '<p class="text-sm text-gray-400 text-center py-8">📭 暂无已下载的视频</p>';
            document.getElementById('cwPagination').innerHTML = '';
            return;
        }

        cwTotalPages = Math.ceil(data.total / cwPageSize);
        list.innerHTML = `
            <div class="overflow-x-auto">
                <table class="w-full text-sm">
                    <thead class="bg-gray-50 border-b">
                        <tr>
                            <th class="px-1 md:px-2 py-2 text-left text-gray-500 font-medium">封面</th>
                            <th class="px-1 md:px-2 py-2 text-left text-gray-500 font-medium">标题 / 作者</th>
                            <th class="px-1 md:px-2 py-2 text-center text-gray-500 font-medium w-12 md:w-14">点赞</th>
                            <th class="px-1 md:px-2 py-2 text-center text-gray-500 font-medium w-12 md:w-14 hidden sm:table-cell">评论</th>
                            <th class="px-1 md:px-2 py-2 text-center text-gray-500 font-medium w-12 md:w-14 hidden md:table-cell">收藏</th>
                            <th class="px-1 md:px-2 py-2 text-center text-gray-500 font-medium w-12 md:w-14 hidden lg:table-cell">分享</th>
                            <th class="px-1 md:px-2 py-2 text-center text-gray-500 font-medium w-12 md:w-14 hidden xl:table-cell">浏览</th>
                            <th class="px-1 md:px-2 py-2 text-center text-gray-500 font-medium w-12 hidden sm:table-cell">时长</th>
                            <th class="px-1 md:px-2 py-2 text-center text-gray-500 font-medium w-14 md:w-16">状态</th>
                            <th class="px-2 md:px-3 py-2 text-center text-gray-500 font-medium w-16 md:w-20">操作</th>
                        </tr>
                    </thead>
                    <tbody>
                        ${data.videos.map(v => `
                            <tr class="border-b border-gray-50 hover:bg-gray-50 transition">
                                <td class="px-1 md:px-2 py-2">
                                    <div class="w-10 h-7 md:w-16 md:h-10 bg-gray-200 rounded overflow-hidden">
                                        ${v.cover_url ? `<img src="${v.cover_url}" class="w-full h-full object-cover" onerror="this.innerHTML='🎬'">` : '🎬'}
                                    </div>
                                </td>
                                <td class="px-1 md:px-2 py-2 min-w-[80px] md:min-w-[150px]">
                                    <div class="text-xs md:text-sm font-medium text-gray-800 line-clamp-2" title="${escapeHtml(v.title || '')}">${escapeHtml(v.title || '(无标题)')}</div>
                                    <div class="text-xs text-gray-400 mt-1">@${escapeHtml(v.author || '未知')}</div>
                                </td>
                                <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-600">${formatNum(v.likes)}</td>
                                <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-600 hidden sm:table-cell">${formatNum(v.comments)}</td>
                                <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-600 hidden md:table-cell">${formatNum(v.collects)}</td>
                                <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-600 hidden lg:table-cell">${formatNum(v.shares)}</td>
                                <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-600 hidden xl:table-cell">${formatNum(v.views)}</td>
                                <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-400 hidden sm:table-cell">${v.duration || '-'}</td>
                                <td class="px-1 md:px-2 py-2 text-center text-xs">
                                    ${v.download_status === 'downloaded' ? '<span class="text-green-600 font-medium">✅</span>' :
                                      v.download_status === 'expired' ? '<span class="text-orange-500 font-medium">⚠️</span>' :
                                      '<span class="text-gray-300">—</span>'}
                                </td>
                                <td class="px-2 md:px-3 py-2 text-center">
                                    ${v.download_status === 'downloaded' ? `
                                    <button onclick="extractExisting('${v.video_id}')"
                                            class="px-1.5 md:px-2 py-1 text-xs bg-amber-50 hover:bg-amber-100 text-amber-600 rounded transition">
                                        提取
                                    </button>` : `<span class="text-xs text-gray-400">—</span>`}
                                </td>
                            </tr>`).join('')}
                    </tbody>
                </table>
            </div>`;
        renderPagination();
    } catch (e) {
        list.innerHTML = `<p class="text-sm text-red-400 text-center py-8">❌ 加载失败: ${e.message}</p>`;
    }
}

function renderPagination() {
    const pg = document.getElementById('cwPagination');
    if (cwTotalPages <= 1) { pg.innerHTML = ''; return; }
    pg.innerHTML = `
        <span class="text-xs text-gray-400">第 ${cwPage}/${cwTotalPages} 页</span>
        ${cwPage > 1 ? `<button onclick="loadVideoList(${cwPage - 1})" class="px-3 py-1 text-xs bg-gray-100 hover:bg-gray-200 rounded-lg transition">上一页</button>` : ''}
        ${cwPage < cwTotalPages ? `<button onclick="loadVideoList(${cwPage + 1})" class="px-3 py-1 text-xs bg-gray-100 hover:bg-gray-200 rounded-lg transition">下一页</button>` : ''}`;
}

// ── Extract from existing video ──────────────────────────────────────────
async function extractExisting(videoId) {
    showResultModal('loading', '⏳ 正在提取文案...');
    try {
        const resp = await fetch(`/api/videos/${videoId}/analyze`, { method: 'POST' });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || '提取失败');
        let text = '';
        if (data.ocr_text) text += data.ocr_text;
        if (data.asr_text) { if (text) text += '\n\n'; text += data.asr_text; }
        if (!text) text = '未提取到文案内容';
        showResultModal('result', text);
    } catch (e) {
        showResultModal('error', '❌ ' + e.message);
    }
}

// ── Result Modal ──────────────────────────────────────────────────────────
function showResultModal(mode, content) {
    const modal = document.getElementById('copywritingModal');
    if (mode === 'loading') {
        modal.classList.remove('hidden');
        modal.innerHTML = `<div class="bg-white rounded-2xl p-6 max-w-lg w-full mx-4 shadow-2xl fade-in"><div class="flex flex-col items-center py-8"><div class="animate-spin rounded-full h-10 w-10 border-4 border-pink-200 border-t-pink-500 mb-4"></div><p class="text-sm text-gray-500">${content}</p></div></div>`;
    } else if (mode === 'error') {
        modal.classList.remove('hidden');
        modal.innerHTML = `<div class="bg-white rounded-2xl p-6 max-w-lg w-full mx-4 shadow-2xl fade-in"><h3 class="text-lg font-semibold mb-3">提取结果</h3><pre class="text-sm text-red-600 whitespace-pre-wrap">${content}</pre><button onclick="closeResultModal()" class="mt-3 w-full py-2 bg-gray-100 hover:bg-gray-200 rounded-xl text-sm transition">关闭</button></div>`;
    } else {
        modal.classList.remove('hidden');
        modal.innerHTML = `<div class="bg-white rounded-2xl p-6 max-w-lg w-full mx-4 shadow-2xl fade-in max-h-[80vh] flex flex-col"><h3 class="text-lg font-semibold mb-3">📝 提取结果</h3><div class="overflow-y-auto flex-1"><pre class="text-sm text-gray-700 whitespace-pre-wrap font-sans leading-relaxed">${escapeHtml(content)}</pre></div><div class="mt-3 pt-3 border-t border-gray-100 flex gap-2"><button onclick="copyModalText()" class="flex-1 py-2.5 bg-pink-500 hover:bg-pink-600 text-white font-medium rounded-xl transition">📋 复制文案</button><button onclick="closeResultModal()" class="flex-1 py-2.5 bg-gray-100 hover:bg-gray-200 text-gray-600 rounded-xl text-sm transition">关闭</button></div></div>`;
        modal._text = content;
    }
}

function closeResultModal() {
    document.getElementById('copywritingModal').classList.add('hidden');
}

function copyModalText() {
    const modal = document.getElementById('copywritingModal');
    const text = modal._text || '';
    navigator.clipboard.writeText(text).then(() => alert('已复制'));
}

function copyText(btn) {
    const text = btn.getAttribute('data-text') || '';
    navigator.clipboard.writeText(text).then(() => {
        btn.textContent = '✅ 已复制';
        setTimeout(() => { btn.textContent = '📋 复制'; }, 2000);
    });
}

function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str || '';
    return div.innerHTML;
}

function escapeAttr(str) {
    return (str || '').replace(/"/g, '&quot;').replace(/\n/g, '\\n');
}

// ── Init ──────────────────────────────────────────────────────────────────
loadVideoList();
