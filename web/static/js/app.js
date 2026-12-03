// 校园跑步数据生成器 - Web前端

let currentJobId = null;
let lastGenResult = null;  // 最近一次生成结果（直接上传复用参数）

// 支持的输出格式白名单（与后端 models.py 校验保持一致）
const OUTPUT_FORMATS = ['fit', 'tcx'];

// 轨迹元数据缓存：id -> {name, lap_distance_km}（来自 /api/tracks，预览卡片表头用）
const trackMetaCache = new Map();

// 页面加载时初始化
// 报告模态框关闭：report-close 按钮 / 点遮罩
document.addEventListener('click', (e) => {
    const m = document.getElementById('report-modal');
    if (!m || m.dataset.open !== 'true') return;
    if (e.target.id === 'report-close' || e.target.id === 'report-modal') {
        m.dataset.open = 'false';
        m.style.display = 'none';
        const fr = document.getElementById('report-frame');
        if (fr) fr.innerHTML = '';
    }
});

// 识别我的设备：登录 + 拉账号真实设备列表，把 device_id 填入「设备信息」tab 的下拉/自定义框
// （C 单文件模式不再放识别按钮，统一在设备信息全局 tab 操作；此处仅保留 detectMyDevice 供 dev-detect-btn 调）
async function detectMyDevice() {
    const res = document.getElementById('dev-detect-result');
    if (!res) return;
    const btn = document.getElementById('dev-detect-btn') || document.getElementById('detect-device-btn');
    // 优先顶部登录态，没有再 prompt
    let phone = '', password = '';
    const c = (typeof obsCreds === 'function') ? obsCreds() : {};
    if (c && c.phone) { phone = c.phone; password = c.password || ''; }
    if (!phone) {
        phone = prompt('账号手机号（识别登录后拉设备）：', '');
        if (!phone) return;
        password = prompt('账号密码：', '') || '';
    }
    // 识别失败：同步把 记录/学期/违规 状态区 打回「未登录」，避免 识别失败但登录态仍显示已登录 造成 全部数据空白 误判
    // （识别走 /api/detect-device 是独立登录，失败时 obs-state 不会自动变 未登录，数据区也不会自动清）
    const preset = (document.getElementById('single-device-preset') || {}).value || 'android_redmi';
    res.textContent = '识别中...';
    res.className = 'dev-detect-result';
    btn.disabled = true;
    try {
        const q = `phone=${encodeURIComponent(phone)}&password=${encodeURIComponent(password)}&device_preset=${encodeURIComponent(preset)}`;
        const r = await fetch(`/api/detect-device?${q}`);
        const j = await r.json();
        if (!j.ok) {
            res.textContent = j.error || ('识别失败(' + r.status + ')');
            res.className = 'dev-detect-result err';
            _obsDetectFailed('识别失败：' + (j.error || ('HTTP ' + r.status)));
        } else {
            // 合并本地历史设备（不登录也能选）+ 当前识别到的
            let all = (j.devices || []).slice();
            try {
                const h = await obsFetch('/api/device-history');
                if (h.ok) {
                    all = (h.devices || []).concat(all);
                }
            } catch (e) { /* 历史扫描失败不影响 */ }
            // 去重 device_id
            const seen = new Set();
            all = all.filter(d => {
                const k = d.device_id || ('noid_' + Math.random());
                if (seen.has(k)) return false;
                seen.add(k);
                return true;
            });
            if (all.length === 0) {
                res.textContent = j.note || '识别成功，但无历史/真机设备（可继续用预设外壳）';
                res.className = 'dev-detect-result';
                return;
            }
            res.textContent = `设备选择（${all.length} 台，含本地历史）：`;
            res.className = 'dev-detect-result ok';
            // 下拉框列全部，自选
            const sel = document.createElement('select');
            sel.className = 'obs-field dev-detect-select';
            sel.style.marginTop = '6px';
            sel.style.minWidth = '260px';
            all.forEach((d, i) => {
                const o = document.createElement('option');
                o.value = String(i);
                const tag = d.source === 'local_history' ? '历史' : (d.source === 'local_persisted' ? '本机' : '识别');
                o.textContent = `${i + 1}. [${tag}] ${d.device_name || d.platform || '设备'} ${d.device_id ? d.device_id.slice(0, 8) + '…' : ''}`;
                o.dataset.dev = JSON.stringify(d);
                sel.appendChild(o);
            });
            sel.addEventListener('change', () => {
                const opt = sel.options[sel.selectedIndex];
                const d = JSON.parse(opt.dataset.dev || '{}');
                applyDetectedDevice(d, res, all.length > 1);
            });
            res.appendChild(sel);
            applyDetectedDevice(all[0], res, all.length > 1);
        }
    } catch (err) {
        res.textContent = '识别请求异常: ' + err.message;
        res.className = 'dev-detect-result err';
            _obsDetectFailed('识别异常：' + err.message);
    } finally {
        btn.disabled = false;
    }
}

// 把识别到的某台真机应用到「自定义 device_id + 平台外壳」
function applyDetectedDevice(d, res, multi) {
    const custom = document.getElementById('single-device-custom');
    if (d.device_id && custom) custom.value = d.device_id;
    const presetSel = document.getElementById('single-device-preset');
    if (presetSel) {
        const isIos = String(d.platform || '').toLowerCase().indexOf('ios') >= 0;
        const vals = Array.from(presetSel.options).map(o => o.value);
        const want = isIos
            ? (vals.indexOf('ios_iphone15') >= 0 ? 'ios_iphone15' : vals[0])
            : (vals.indexOf('android_redmi') >= 0 ? 'android_redmi' : vals[0]);
        presetSel.value = want;
    }
    if (res) {
        const old = res.querySelector('.dev-detect-picked');
        if (old) old.remove();
        const t = document.createElement('div');
        t.className = 'dev-detect-picked';
        t.textContent = `已套用真机 ${d.device_id ? d.device_id.slice(0, 8) + '…' : '(未知)'}（${d.device_name || '未知机型'} · ${d.platform || '?'})` +
            (multi ? ' · 点上方其他设备可切换' : '');
        res.appendChild(t);
    }
}

document.addEventListener('DOMContentLoaded', async () => {
    initDates();
    initTabs();
    initCalendar();
    loadAppVersion();
    initObserve();
    initDeviceShellToggle();
    await loadTracks();
    await loadTemplates();
    initForms();
});

// 设备外壳：选「自定义外壳」展开手输区，选预设则收起
function initDeviceShellToggle() {
    const sel = document.getElementById('single-device-preset');
    // C 单文件模式已删自定义外壳手输区，外壳/品牌/机型统一在「设备信息」全局 tab 配置
    // 这里只保留：选 custom 时把自定义 device_id 输入框的焦点提示（无 UI 变化）
}

// 加载并展示应用版本号（来自 /api/version 的 Python 侧元数据）
// 版本号是非关键装饰信息：请求失败时静默降级，元素保持留空，不弹错误提示
async function loadAppVersion() {
    try {
        const response = await fetch('/api/version');
        if (!response.ok) return;
        const data = await response.json();
        const el = document.getElementById('app-version');
        if (el && data.version) {
            el.textContent = `v${data.version}`;
            el.title = data.name || '';
        }
        const aboutEl = document.getElementById('about-version');
        if (aboutEl && data.version) aboutEl.textContent = data.version;
    } catch (error) {
        // 静默降级，保持留空
    }
}

// 初始化日期默认值
function initDates() {
    const today = new Date();
    const weekLater = new Date(today.getTime() + 7 * 24 * 60 * 60 * 1000);
    const dateFormat = (d) => d.toISOString().split('T')[0];

    document.getElementById('daily-start-date').value = dateFormat(today);
    document.getElementById('daily-end-date').value = dateFormat(weekLater);
    document.getElementById('total-start-date').value = dateFormat(today);
    document.getElementById('total-end-date').value = dateFormat(weekLater);
    document.getElementById('single-date').value = dateFormat(today);
}

// ============================================================
// 日历选择器（指定日期批量模式）
// ============================================================
const calendarState = {
    currentYear: new Date().getFullYear(),
    currentMonth: new Date().getMonth(), // 0-based
    selectedDates: new Set(), // 存储 "YYYY-MM-DD" 格式
};

// 折叠态最多展示的日期标签数：超出部分收进「+N 天」，点击展开（issue #43）
const MAX_COLLAPSED_TAGS = 8;
let datesTagsExpanded = false;

function initCalendar() {
    renderCalendar();
    document.getElementById('cal-prev').addEventListener('click', () => {
        calendarState.currentMonth--;
        if (calendarState.currentMonth < 0) {
            calendarState.currentMonth = 11;
            calendarState.currentYear--;
        }
        renderCalendar();
    });
    document.getElementById('cal-next').addEventListener('click', () => {
        calendarState.currentMonth++;
        if (calendarState.currentMonth > 11) {
            calendarState.currentMonth = 0;
            calendarState.currentYear++;
        }
        renderCalendar();
    });
    document.getElementById('cal-clear').addEventListener('click', () => {
        calendarState.selectedDates.clear();
        renderCalendar();
        renderSelectedTags();
    });
    document.getElementById('cal-select-weekdays').addEventListener('click', () => {
        selectDaysByType('weekday');
    });
    document.getElementById('cal-select-weekends').addEventListener('click', () => {
        selectDaysByType('weekend');
    });
}

function renderCalendar() {
    const year = calendarState.currentYear;
    const month = calendarState.currentMonth;

    // 更新标题
    const monthNames = ['1月', '2月', '3月', '4月', '5月', '6月',
                        '7月', '8月', '9月', '10月', '11月', '12月'];
    document.getElementById('cal-title').textContent = `${year}年 ${monthNames[month]}`;

    const grid = document.getElementById('cal-grid');
    grid.innerHTML = '';

    const today = new Date();
    const todayStr = formatDateStr(today);

    // 本月第一天是星期几（0=日,1=一,...,6=六）=> 转换为周一=0
    const firstDay = new Date(year, month, 1);
    let startWeekday = firstDay.getDay() - 1; // 周一=0
    if (startWeekday < 0) startWeekday = 6; // 周日 => 6

    // 本月天数
    const daysInMonth = new Date(year, month + 1, 0).getDate();

    // 上月补位
    const prevMonthDays = new Date(year, month, 0).getDate();
    for (let i = startWeekday - 1; i >= 0; i--) {
        const day = prevMonthDays - i;
        const el = document.createElement('div');
        el.className = 'cal-day cal-empty cal-other-month';
        el.textContent = day;
        grid.appendChild(el);
    }

    // 本月日期
    for (let d = 1; d <= daysInMonth; d++) {
        const dateStr = formatDateStr(new Date(year, month, d));
        const el = document.createElement('div');
        el.className = 'cal-day';
        el.textContent = d;

        // 判断是否周末（0=日, 6=六）
        const dayOfWeek = new Date(year, month, d).getDay();
        if (dayOfWeek === 0 || dayOfWeek === 6) {
            el.classList.add('cal-weekend');
        }

        if (dateStr === todayStr) {
            el.classList.add('cal-today');
        }

        if (calendarState.selectedDates.has(dateStr)) {
            el.classList.add('cal-selected');
        }

        el.addEventListener('click', () => toggleDate(dateStr, el));
        grid.appendChild(el);
    }

    // 下月补位（补齐到6行 = 42格）
    const totalCells = grid.children.length;
    const remaining = totalCells <= 35 ? (35 - totalCells) : (42 - totalCells);
    for (let i = 1; i <= remaining; i++) {
        const el = document.createElement('div');
        el.className = 'cal-day cal-empty cal-other-month';
        el.textContent = i;
        grid.appendChild(el);
    }
}

function toggleDate(dateStr, el) {
    if (calendarState.selectedDates.has(dateStr)) {
        calendarState.selectedDates.delete(dateStr);
        el.classList.remove('cal-selected');
    } else {
        calendarState.selectedDates.add(dateStr);
        el.classList.add('cal-selected');
    }
    renderSelectedTags();
}

function renderSelectedTags() {
    const container = document.getElementById('selected-dates-tags');
    const countEl = document.getElementById('dates-count');
    const dates = Array.from(calendarState.selectedDates).sort();

    countEl.textContent = `(已选 ${dates.length} 天)`;

    if (dates.length === 0) {
        datesTagsExpanded = false;
        document.getElementById('dates-tags-toggle')?.remove();
        container.innerHTML = '<span class="dates-placeholder">点击日历上的日期进行选择</span>';
        return;
    }

    // 数量回落到阈值内时自动回到折叠态
    if (dates.length <= MAX_COLLAPSED_TAGS) {
        datesTagsExpanded = false;
    }

    // 用 DOM API 构建：日期字符串可能来自上传的模板文件，
    // 只经 textContent/dataset 写入，禁止拼入 innerHTML（防存储型 XSS，与 loadTracks 同策略）
    const weekdays = ['日', '一', '二', '三', '四', '五', '六'];
    container.innerHTML = '';
    const visibleDates = datesTagsExpanded ? dates : dates.slice(0, MAX_COLLAPSED_TAGS);
    visibleDates.forEach(d => {
        const dt = new Date(d + 'T00:00:00');
        // 非法日期字符串（模板中的脏数据）直接显示原文，避免渲染出 "NaN-NaN 周NaN"
        const label = Number.isNaN(dt.getTime())
            ? d
            : `${(dt.getMonth()+1).toString().padStart(2,'0')}-${dt.getDate().toString().padStart(2,'0')} 周${weekdays[dt.getDay()]}`;

        const tag = document.createElement('span');
        tag.className = 'date-tag';
        tag.dataset.date = d;
        tag.appendChild(document.createTextNode(label));

        const remove = document.createElement('span');
        remove.className = 'tag-remove';
        remove.textContent = '×';
        remove.addEventListener('click', () => removeDateTag(d));
        tag.appendChild(remove);

        container.appendChild(tag);
    });

    // 超出阈值时在标签盒下方显示「+N 天 / 收起」切换按钮。
    // 置于滚动容器外：<button> 键盘可达，展开大量日期时不会被滚出视口
    let toggleBtn = document.getElementById('dates-tags-toggle');
    if (dates.length > MAX_COLLAPSED_TAGS) {
        if (!toggleBtn) {
            toggleBtn = document.createElement('button');
            toggleBtn.type = 'button';
            toggleBtn.id = 'dates-tags-toggle';
            toggleBtn.className = 'tag-toggle-btn';
            toggleBtn.addEventListener('click', () => {
                datesTagsExpanded = !datesTagsExpanded;
                renderSelectedTags();
            });
            container.parentElement.appendChild(toggleBtn);
        }
        toggleBtn.textContent = datesTagsExpanded
            ? '收起'
            : `+${dates.length - MAX_COLLAPSED_TAGS} 天`;
    } else {
        toggleBtn?.remove();
    }
}

function removeDateTag(dateStr) {
    calendarState.selectedDates.delete(dateStr);
    renderSelectedTags();
    renderCalendar(); // 刷新日历上的选中状态
}

function selectDaysByType(type) {
    const year = calendarState.currentYear;
    const month = calendarState.currentMonth;
    const daysInMonth = new Date(year, month + 1, 0).getDate();

    for (let d = 1; d <= daysInMonth; d++) {
        const dayOfWeek = new Date(year, month, d).getDay();
        const dateStr = formatDateStr(new Date(year, month, d));
        if (type === 'weekday' && dayOfWeek >= 1 && dayOfWeek <= 5) {
            calendarState.selectedDates.add(dateStr);
        } else if (type === 'weekend' && (dayOfWeek === 0 || dayOfWeek === 6)) {
            calendarState.selectedDates.add(dateStr);
        }
    }
    renderCalendar();
    renderSelectedTags();
}

function formatDateStr(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
}

// 获取当前选中的输出格式（脏值兜底为默认 fit）
function getSelectedFormat() {
    const sel = document.querySelector('.mode-content.active .output-format');
    return sel && OUTPUT_FORMATS.includes(sel.value) ? sel.value : 'fit';
}

// 初始化Tab切换
function initTabs() {
    const tabButtons = document.querySelectorAll('.tab-button');
    const modeContents = document.querySelectorAll('.mode-content');

    tabButtons.forEach(button => {
        button.addEventListener('click', () => {
            const mode = button.dataset.mode;

            tabButtons.forEach(btn => btn.classList.remove('active'));
            button.classList.add('active');

            modeContents.forEach(content => {
                content.classList.remove('active');
                if (content.id === `${mode}-mode`) {
                    content.classList.add('active');
                }
            });
        });
    });
}

// 加载轨迹列表
async function loadTracks() {
    try {
        const response = await fetch('/api/tracks');
        if (!response.ok) throw new Error('加载轨迹失败');

        const tracks = await response.json();
        const select = document.getElementById('track-select');
        // 用 DOM API 构建（name 来自 JSON 文件的任意文本，禁止拼入 innerHTML 防存储型 XSS）
        select.replaceChildren();
        // 「纯城市+经纬度」模式：不读轨迹文件，现场合成环形轨迹（Neko 对齐），
        // 需要表单/全局配置里的 anchor_lat/anchor_lng。放在最前方便手选。
        select.add(new Option('纯城市+经纬度（不读轨迹文件）', 'none'));
        tracks.forEach(t => select.add(new Option(`${t.name} (${t.lap_distance_km}km/圈)`, t.id)));

        // 默认选中「冰岛环岛」轨迹（异地锚点默认），保证地图/预览默认画在冰岛，
        // 而不是文件系统顺序里碰巧排前的贵州操场预设。
        const DEF_TRACK = 'iceland_loop';
        if (tracks.some(t => t.id === DEF_TRACK)) select.value = DEF_TRACK;

        trackMetaCache.clear();
        tracks.forEach(t => trackMetaCache.set(t.id, t));
        updateTrackPreview();
    } catch (error) {
        showMessage('加载轨迹列表失败: ' + error.message, 'error');
    }
}

// 同步左栏轨迹预览卡片到当前下拉选择（列表加载完成、手动切换、模板应用后调用）
function updateTrackPreview() {
    if (typeof TrackPreview === 'undefined') return;  // 预览脚本加载失败时优雅降级
    const trackId = document.getElementById('track-select').value;
    const meta = trackMetaCache.get(trackId);
    if (trackId && meta) {
        TrackPreview.show(trackId, meta);
    } else {
        TrackPreview.reset();
    }
}

// 本地模板缓存键
const TEMPLATE_CACHE_KEY = 'template_cache';

// 保存模板到本地缓存
function saveTemplateToLocal(template) {
    const cache = JSON.parse(localStorage.getItem(TEMPLATE_CACHE_KEY) || '{}');
    cache[template.id] = template;
    localStorage.setItem(TEMPLATE_CACHE_KEY, JSON.stringify(cache));
}

// 获取本地缓存的模板列表
function getLocalTemplates() {
    const cache = JSON.parse(localStorage.getItem(TEMPLATE_CACHE_KEY) || '{}');
    return Object.values(cache);
}

// 从本地缓存删除模板
function removeLocalTemplate(id) {
    const cache = JSON.parse(localStorage.getItem(TEMPLATE_CACHE_KEY) || '{}');
    delete cache[id];
    localStorage.setItem(TEMPLATE_CACHE_KEY, JSON.stringify(cache));
}

// 加载模板列表
async function loadTemplates() {
    try {
        const response = await fetch('/api/templates');
        if (!response.ok) throw new Error('加载模板失败');

        const templates = await response.json();
        const select = document.getElementById('template-select');

        // 构建下拉框选项
        let optionsHtml = '<option value="">不使用模板</option>' +
            '<option value="__upload__">上传模板...</option>';

        // 服务器模板
        templates.forEach(t => {
            optionsHtml += `<option value="${t.id}">${t.name}</option>`;
        });

        // 本地缓存模板
        const localTemplates = getLocalTemplates();
        if (localTemplates.length > 0) {
            optionsHtml += '<optgroup label="本地模板">';
            localTemplates.forEach(t => {
                optionsHtml += `<option value="local_${t.id}">${t.name}</option>`;
            });
            optionsHtml += '</optgroup>';
        }

        select.innerHTML = optionsHtml;

        // 监听模板选择变化
        select.addEventListener('change', async (e) => {
            const templateId = e.target.value;
            if (!templateId) {
                resetFormsToDefaults();
                return;
            }
            if (templateId === '__upload__') {
                document.getElementById('template-upload').click();
                return;
            }
            if (templateId.startsWith('local_')) {
                // 本地模板
                const id = templateId.replace('local_', '');
                const cache = JSON.parse(localStorage.getItem(TEMPLATE_CACHE_KEY) || '{}');
                if (cache[id]) {
                    applyTemplateToForms(cache[id]);
                }
                return;
            }
            try {
                const resp = await fetch(`/api/template/${templateId}`);
                if (!resp.ok) throw new Error('获取模板失败');
                const template = await resp.json();
                applyTemplateToForms(template);
            } catch (error) {
                showMessage('加载模板失败: ' + error.message, 'error');
            }
        });

        // 监听文件上传
        document.getElementById('template-upload').addEventListener('change', handleTemplateUpload);
    } catch (error) {
        showMessage('加载模板列表失败: ' + error.message, 'error');
    }
}

// 处理模板文件上传
function handleTemplateUpload(e) {
    const file = e.target.files[0];
    if (!file) {
        // 用户取消选择，恢复下拉框
        document.getElementById('template-select').value = '';
        return;
    }

    const reader = new FileReader();
    reader.onload = (event) => {
        try {
            const template = JSON.parse(event.target.result);
            // 保存到本地缓存
            saveTemplateToLocal(template);
            // 应用模板到表单
            applyTemplateToForms(template);
            showMessage('模板导入成功', 'success');
            // 刷新模板列表以显示本地模板
            loadTemplates();
            // 选中新导入的模板
            document.getElementById('template-select').value = `local_${template.id}`;
        } catch (error) {
            showMessage('模板文件格式错误: ' + error.message, 'error');
        }
    };
    reader.readAsText(file);
    e.target.value = '';
}

// 切换到指定模式
function switchToMode(mode) {
    const tabButton = document.querySelector(`.tab-button[data-mode="${mode}"]`);
    if (tabButton && !tabButton.classList.contains('active')) {
        tabButton.click();
    }
}

// 应用模板到表单
function applyTemplateToForms(template) {
    // 检查哪个配置节有内容，自动切换到对应模式
    const hasDaily = template.daily_config && Object.keys(template.daily_config).length > 0;
    const hasTotal = template.total_config && Object.keys(template.total_config).length > 0;
    const hasSingle = template.single_config && Object.keys(template.single_config).length > 0;
    const hasDates = template.dates_config && Object.keys(template.dates_config).length > 0;

    if (hasDaily) {
        switchToMode('daily');
    } else if (hasTotal) {
        switchToMode('total');
    } else if (hasSingle) {
        switchToMode('single');
    } else if (hasDates) {
        switchToMode('dates');
    }

    const activeMode = document.querySelector('.mode-content.active').id;
    let config = {};

    // 根据当前模式获取对应配置
    if (activeMode === 'daily-mode' && template.daily_config) {
        config = template.daily_config;
    } else if (activeMode === 'total-mode' && template.total_config) {
        config = template.total_config;
    } else if (activeMode === 'single-mode' && template.single_config) {
        config = template.single_config;
    } else if (activeMode === 'dates-mode' && template.dates_config) {
        config = template.dates_config;
    } else {
        // 兼容旧格式（无模式分离）
        config = template.generation_config || {};
    }

    // 应用轨迹选择
    if (template.track_id) {
        document.getElementById('track-select').value = template.track_id;
        updateTrackPreview();  // 程序化设 value 不触发 change 事件，需显式刷新预览
    }

    // 应用输出格式（白名单过滤，脏值保持默认 FIT）
    if (OUTPUT_FORMATS.includes(config.output_format)) {
        document.querySelectorAll('.output-format').forEach(sel => {
            sel.value = config.output_format;
        });
    }

    // 通用字段（配速、时间）
    if (config.min_pace !== undefined) {
        document.getElementById('daily-min-pace').value = config.min_pace;
        document.getElementById('total-min-pace').value = config.min_pace;
        document.getElementById('dates-min-pace').value = config.min_pace;
    }
    if (config.max_pace !== undefined) {
        document.getElementById('daily-max-pace').value = config.max_pace;
        document.getElementById('total-max-pace').value = config.max_pace;
        document.getElementById('dates-max-pace').value = config.max_pace;
    }
    if (config.start_time_min !== undefined) {
        document.getElementById('daily-start-time-min').value = config.start_time_min;
        document.getElementById('total-start-time-min').value = config.start_time_min;
        document.getElementById('dates-start-time-min').value = config.start_time_min;
    } else if (config.start_hour_min !== undefined) {
        // 向后兼容旧模板
        const minTime = String(config.start_hour_min).padStart(2, '0') + ':00';
        document.getElementById('daily-start-time-min').value = minTime;
        document.getElementById('total-start-time-min').value = minTime;
        document.getElementById('dates-start-time-min').value = minTime;
    }
    if (config.start_time_max !== undefined) {
        document.getElementById('daily-start-time-max').value = config.start_time_max;
        document.getElementById('total-start-time-max').value = config.start_time_max;
        document.getElementById('dates-start-time-max').value = config.start_time_max;
    } else if (config.start_hour_max !== undefined) {
        // 向后兼容旧模板
        const maxTime = String(config.start_hour_max).padStart(2, '0') + ':00';
        document.getElementById('daily-start-time-max').value = maxTime;
        document.getElementById('total-start-time-max').value = maxTime;
        document.getElementById('dates-start-time-max').value = maxTime;
    }

    // 处理恒定配速checkbox（模板的enable_pace_fluctuation是true表示启用，checkbox是checked表示禁用）
    const dailyNoFluctuation = document.getElementById('daily-no-fluctuation');
    const totalNoFluctuation = document.getElementById('total-no-fluctuation');
    const dailyNoTrack = document.getElementById('daily-no-track');
    const totalNoTrack = document.getElementById('total-no-track');
    const dailyNoCorrection = document.getElementById('daily-no-correction');
    const totalNoCorrection = document.getElementById('total-no-correction');

    if (config.enable_pace_fluctuation !== undefined) {
        if (dailyNoFluctuation) dailyNoFluctuation.checked = !config.enable_pace_fluctuation;
        if (totalNoFluctuation) totalNoFluctuation.checked = !config.enable_pace_fluctuation;
    }
    if (config.include_track !== undefined) {
        if (dailyNoTrack) dailyNoTrack.checked = !config.include_track;
        if (totalNoTrack) totalNoTrack.checked = !config.include_track;
    }
    if (config.apply_correction !== undefined) {
        if (dailyNoCorrection) dailyNoCorrection.checked = !config.apply_correction;
        if (totalNoCorrection) totalNoCorrection.checked = !config.apply_correction;
    }

    // 日期字段
    if (config.start_date) {
        document.getElementById('daily-start-date').value = config.start_date;
        document.getElementById('total-start-date').value = config.start_date;
    }
    if (config.end_date) {
        document.getElementById('daily-end-date').value = config.end_date;
        document.getElementById('total-end-date').value = config.end_date;
    }

    // 每日模式特有字段
    if (activeMode === 'daily-mode') {
        if (config.min_km !== undefined) {
            document.getElementById('daily-min-km').value = config.min_km;
        }
        if (config.max_km !== undefined) {
            document.getElementById('daily-max-km').value = config.max_km;
        }
    }

    // 总公里数模式特有字段
    if (activeMode === 'total-mode') {
        if (config.total_km !== undefined) {
            document.getElementById('total-km').value = config.total_km;
        }
        if (config.weekend_factor !== undefined) {
            document.getElementById('total-weekend-factor').value = config.weekend_factor;
        }
        if (config.min_daily_km !== undefined) {
            document.getElementById('total-min-daily').value = config.min_daily_km;
        }
        if (config.max_daily_km !== undefined) {
            document.getElementById('total-max-daily').value = config.max_daily_km;
        }
        if (config.rest_days_per_week !== undefined) {
            document.getElementById('total-rest-days').value = config.rest_days_per_week;
        }
    }

    // 单文件模式字段
    if (activeMode === 'single-mode') {
        if (config.pace !== undefined) {
            document.getElementById('single-pace').value = config.pace;
        }
    }

    // 指定日期批量模式字段
    if (activeMode === 'dates-mode') {
        if (config.min_km !== undefined) {
            document.getElementById('dates-min-km').value = config.min_km;
        }
        if (config.max_km !== undefined) {
            document.getElementById('dates-max-km').value = config.max_km;
        }
        if (config.dates && Array.isArray(config.dates)) {
            calendarState.selectedDates = new Set(config.dates);
            renderCalendar();
            renderSelectedTags();
        }
    }
}

// 重置表单为默认值
function resetFormsToDefaults() {
    // 每日模式默认值
    document.getElementById('daily-min-km').value = 2.0;
    document.getElementById('daily-max-km').value = 5.0;
    document.getElementById('daily-min-pace').value = 7.0;
    document.getElementById('daily-max-pace').value = 8.0;
    document.getElementById('daily-start-time-min').value = '06:00';
    document.getElementById('daily-start-time-max').value = '08:00';

    // 总公里数模式默认值
    document.getElementById('total-weekend-factor').value = 1.5;
    document.getElementById('total-min-daily').value = 2.0;
    document.getElementById('total-max-daily').value = 8.0;
    document.getElementById('total-rest-days').value = 1;
    document.getElementById('total-min-pace').value = 7.0;
    document.getElementById('total-max-pace').value = 8.0;
    document.getElementById('total-start-time-min').value = '06:00';
    document.getElementById('total-start-time-max').value = '08:00';

    // 指定日期批量模式默认值
    document.getElementById('dates-min-km').value = 2.0;
    document.getElementById('dates-max-km').value = 5.0;
    document.getElementById('dates-min-pace').value = 7.0;
    document.getElementById('dates-max-pace').value = 8.0;
    document.getElementById('dates-start-time-min').value = '06:00';
    document.getElementById('dates-start-time-max').value = '08:00';

    // 输出格式重置为默认 FIT
    document.querySelectorAll('.output-format').forEach(sel => {
        sel.value = 'fit';
    });
}

// 初始化表单提交
function initForms() {
    document.getElementById('track-select').addEventListener('change', updateTrackPreview);
    document.getElementById('daily-form').addEventListener('submit', handleDailySubmit);
    document.getElementById('total-form').addEventListener('submit', handleTotalSubmit);
    document.getElementById('single-form').addEventListener('submit', handleSingleSubmit);
    document.getElementById('dates-form').addEventListener('submit', handleDatesSubmit);
    document.getElementById('download-btn').addEventListener('click', downloadFiles);
    document.getElementById('daily-export-btn').addEventListener('click', showExportModal);
    document.getElementById('total-export-btn').addEventListener('click', showExportModal);
    document.getElementById('single-export-btn').addEventListener('click', showExportModal);
    document.getElementById('dates-export-btn').addEventListener('click', showExportModal);
    document.getElementById('export-form').addEventListener('submit', handleExportSubmit);
    document.querySelector('#export-modal .modal-close').addEventListener('click', hideExportModal);
    document.querySelector('#export-modal .modal-cancel').addEventListener('click', hideExportModal);
}

// 显示导出模态框
function showExportModal() {
    document.getElementById('export-template-name').value = '';
    document.getElementById('export-modal').style.display = 'flex';
}

// 隐藏导出模态框
function hideExportModal() {
    document.getElementById('export-modal').style.display = 'none';
}

// 处理导出提交
function handleExportSubmit(e) {
    e.preventDefault();
    const name = document.getElementById('export-template-name').value.trim();
    if (!name) return;
    hideExportModal();
    doExportTemplate(name);
}

// 执行导出
let pendingExportConfig = null;

function doExportTemplate(name) {
    const data = getCurrentActiveFormData();
    const activeMode = document.querySelector('.mode-content.active').id;

    let config = {};
    if (activeMode === 'daily-mode') {
        config = {
            min_pace: data.min_pace,
            max_pace: data.max_pace,
            start_time_min: data.start_time_min,
            start_time_max: data.start_time_max,
            start_date: data.start_date,
            end_date: data.end_date,
            min_km: data.min_km,
            max_km: data.max_km,
            include_track: data.include_track,
            apply_correction: data.apply_correction,
            enable_pace_fluctuation: data.enable_pace_fluctuation,
            output_format: data.output_format,
        };
    } else if (activeMode === 'total-mode') {
        config = {
            min_pace: data.min_pace,
            max_pace: data.max_pace,
            start_time_min: data.start_time_min,
            start_time_max: data.start_time_max,
            start_date: data.start_date,
            end_date: data.end_date,
            total_km: data.total_km,
            weekend_factor: data.weekend_factor,
            min_daily_km: data.min_daily_km,
            max_daily_km: data.max_daily_km,
            rest_days_per_week: data.rest_days_per_week,
            include_track: data.include_track,
            apply_correction: data.apply_correction,
            enable_pace_fluctuation: data.enable_pace_fluctuation,
            output_format: data.output_format,
        };
    } else if (activeMode === 'dates-mode') {
        config = {
            dates: data.dates,
            min_km: data.min_km,
            max_km: data.max_km,
            min_pace: data.min_pace,
            max_pace: data.max_pace,
            start_time_min: data.start_time_min,
            start_time_max: data.start_time_max,
            output_format: data.output_format,
        };
    } else {
        config = {
            pace: data.pace,
            include_track: data.include_track,
            apply_correction: data.apply_correction,
            enable_pace_fluctuation: data.enable_pace_fluctuation,
            output_format: data.output_format,
        };
    }

    const template = {
        id: `custom_${Date.now()}`,
        name: name,
        description: '',
        track_id: data.track_id || '',
        daily_config: activeMode === 'daily-mode' ? config : {},
        total_config: activeMode === 'total-mode' ? config : {},
        single_config: activeMode === 'single-mode' ? config : {},
        dates_config: activeMode === 'dates-mode' ? config : {},
    };

    // 保存到本地缓存
    saveTemplateToLocal(template);

    // 下载JSON文件
    const blob = new Blob([JSON.stringify(template, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${name.replace(/[^a-zA-Z0-9一-龥]/g, '_')}_${Date.now()}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);

    showMessage('模板已导出', 'success');
}

// 获取当前活动表单的配置数据
function getCurrentActiveFormData() {
    const activeMode = document.querySelector('.mode-content.active').id;

    if (activeMode === 'daily-mode') {
        return collectDailyFormData();
    } else if (activeMode === 'total-mode') {
        return collectTotalFormData();
    } else if (activeMode === 'dates-mode') {
        return collectDatesFormData();
    } else {
        return collectSingleFormData();
    }
}

// 处理每日模式提交
async function handleDailySubmit(e) {
    e.preventDefault();
    const data = collectDailyFormData();
    await generate('daily', data);
}

// 处理总公里数模式提交
async function handleTotalSubmit(e) {
    e.preventDefault();
    const data = collectTotalFormData();
    await generate('total', data);
}

// 处理单文件模式提交
async function handleSingleSubmit(e) {
    e.preventDefault();
    const data = collectSingleFormData();
    await generate('single', data);
}

// 收集每日表单数据
function collectDailyFormData() {
    const trackId = document.getElementById('track-select').value;
    const templateId = document.getElementById('template-select').value;

    return {
        track_id: trackId,
        template_id: templateId || undefined,
        start_date: document.getElementById('daily-start-date').value,
        end_date: document.getElementById('daily-end-date').value,
        min_km: parseFloat(document.getElementById('daily-min-km').value),
        max_km: parseFloat(document.getElementById('daily-max-km').value),
        min_pace: parseFloat(document.getElementById('daily-min-pace').value),
        max_pace: parseFloat(document.getElementById('daily-max-pace').value),
        start_time_min: document.getElementById('daily-start-time-min').value || '06:00',
        start_time_max: document.getElementById('daily-start-time-max').value || '08:00',
        duration_min: (function(){ var v = document.getElementById('daily-duration-min'); return v && v.value ? parseFloat(v.value) : undefined; })(),
        output_dir: document.getElementById('daily-output-dir').value,
        include_track: !(document.getElementById('daily-no-track')?.checked ?? false),
        apply_correction: !(document.getElementById('daily-no-correction')?.checked ?? false),
        enable_pace_fluctuation: !(document.getElementById('daily-no-fluctuation')?.checked ?? false),
        output_format: getSelectedFormat(),
        // B1：A/D 也跟随全局 城市/经纬度/海拔/形态/输出（设备信息 tab 一处填好 ABCD 共用）
        city: (document.getElementById('daily-city')?.value || '').trim() || undefined,
        anchor_lat: (function(){ var v = document.getElementById('daily-anchor-lat'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        anchor_lng: (function(){ var v = document.getElementById('daily-anchor-lng'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        altitude_min: (function(){ var v = document.getElementById('daily-alt-min'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        altitude_max: (function(){ var v = document.getElementById('daily-alt-max'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        pace_profile: (document.getElementById('daily-pace-profile')?.value || 'shape'),
    };
}

// 收集总公里数表单数据
function collectTotalFormData() {
    const trackId = document.getElementById('track-select').value;
    const templateId = document.getElementById('template-select').value;

    return {
        track_id: trackId,
        template_id: templateId || undefined,
        start_date: document.getElementById('total-start-date').value,
        end_date: document.getElementById('total-end-date').value,
        total_km: parseFloat(document.getElementById('total-km').value),
        weekend_factor: parseFloat(document.getElementById('total-weekend-factor').value),
        min_daily_km: parseFloat(document.getElementById('total-min-daily').value),
        max_daily_km: parseFloat(document.getElementById('total-max-daily').value),
        rest_days_per_week: parseInt(document.getElementById('total-rest-days').value),
        min_pace: parseFloat(document.getElementById('total-min-pace').value),
        max_pace: parseFloat(document.getElementById('total-max-pace').value),
        start_time_min: document.getElementById('total-start-time-min').value || '06:00',
        start_time_max: document.getElementById('total-start-time-max').value || '08:00',
        duration_min: (function(){ var v = document.getElementById('total-duration-min'); return v && v.value ? parseFloat(v.value) : undefined; })(),
        output_dir: document.getElementById('total-output-dir').value,
        output_format: getSelectedFormat(),
        // B1：B 也跟随全局 城市/经纬度/海拔/形态/输出
        city: (document.getElementById('total-city')?.value || '').trim() || undefined,
        anchor_lat: (function(){ var v = document.getElementById('total-anchor-lat'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        anchor_lng: (function(){ var v = document.getElementById('total-anchor-lng'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        altitude_min: (function(){ var v = document.getElementById('total-alt-min'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        altitude_max: (function(){ var v = document.getElementById('total-alt-max'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        pace_profile: (document.getElementById('total-pace-profile')?.value || 'shape'),
    };
}

// 收集单文件表单数据
function collectSingleFormData() {
    const trackId = document.getElementById('track-select').value;
    const templateId = document.getElementById('template-select').value;
    const pace = document.getElementById('single-pace').value;

    return {
        track_id: trackId,
        template_id: templateId || undefined,
        date: document.getElementById('single-date').value,
        distance: parseFloat(document.getElementById('single-distance').value),
        pace: pace ? parseFloat(pace) : undefined,
        output_dir: document.getElementById('single-output-dir').value,
        start_time_min: document.getElementById('single-start-time').value || '07:00',
        start_time_max: document.getElementById('single-start-time').value || '07:00',
        include_track: !(document.getElementById('single-no-track')?.checked ?? false),
        apply_correction: !(document.getElementById('single-no-correction')?.checked ?? false),
        enable_pace_fluctuation: !(document.getElementById('single-no-fluctuation')?.checked ?? false),
        output_format: getSelectedFormat(),
        duration_min: (function(){ var v = document.getElementById('single-duration-min'); return v && v.value ? parseFloat(v.value) : undefined; })(),
        // 每公里配速区间（最快~最慢 min/km）：填了则优先于 single-pace，区间内随机
        single_pace_min: (function(){ var v = document.getElementById('single-pace-min'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        single_pace_max: (function(){ var v = document.getElementById('single-pace-max'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        // 配速形态：shape/uniform/even_pace/positive/random（默认 shape）
        pace_profile: (function(){ var v = document.getElementById('single-pace-profile'); return v ? v.value : 'shape'; })(),
        device_preset: document.getElementById('single-device-preset').value,
        device_custom: (document.getElementById('single-device-custom')?.value || '').trim() || undefined,
        // UUID 上传形态：走全局 dev-uuid-form（C 模式无本地控件，统一读设备信息 tab 全局值；
        // 读不到则 undefined，由后端 _merge_global_profile 补全局 device_profile 值）
        device_id_form: (document.getElementById('dev-uuid-form')?.value || '').trim() || undefined,
        // 自定义外壳（系统/机型/品牌/版本/像素）统一走「设备信息」全局 tab 的 device_profile，
        // C 单文件模式不再手输外壳，只保留识别到的 device_id（single-device-custom）
        city: document.getElementById('single-city').value || '冰岛',
        altitude_min: (function(){ var v = document.getElementById('single-alt-min'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        altitude_max: (function(){ var v = document.getElementById('single-alt-max'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        ref_rrid: (document.getElementById('single-ref').value || '').trim() || undefined,
        // 体重 kg：填了才传（后端 _merge_global_profile 会补全局值，默认 68）
        weight_kg: (function(){ var v = document.getElementById('single-weight'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        // 起点经纬度锚点（Neko 对齐）：填了则轨迹平移到该点，与城市一致
        anchor_lat: (function(){ var v = document.getElementById('single-anchor-lat'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        anchor_lng: (function(){ var v = document.getElementById('single-anchor-lng'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        create_report: document.getElementById('single-open-report').checked,
        direct_submit: document.getElementById('single-direct-submit').checked,
    };
}

// 处理指定日期批量模式提交
async function handleDatesSubmit(e) {
    e.preventDefault();
    if (calendarState.selectedDates.size === 0) {
        showMessage('请至少选择一个日期', 'error');
        return;
    }
    const data = collectDatesFormData();
    await generate('dates', data);
}

// 收集指定日期批量表单数据
function collectDatesFormData() {
    const trackId = document.getElementById('track-select').value;
    const templateId = document.getElementById('template-select').value;
    const dates = Array.from(calendarState.selectedDates).sort();

    return {
        track_id: trackId,
        template_id: templateId || undefined,
        dates: dates,
        min_km: parseFloat(document.getElementById('dates-min-km').value),
        max_km: parseFloat(document.getElementById('dates-max-km').value),
        min_pace: parseFloat(document.getElementById('dates-min-pace').value),
        max_pace: parseFloat(document.getElementById('dates-max-pace').value),
        start_time_min: document.getElementById('dates-start-time-min').value || '06:00',
        start_time_max: document.getElementById('dates-start-time-max').value || '08:00',
        duration_min: (function(){ var v = document.getElementById('dates-duration-min'); return v && v.value ? parseFloat(v.value) : undefined; })(),
        output_dir: document.getElementById('dates-output-dir').value,
        output_format: getSelectedFormat(),
        // B1：D 也跟随全局 城市/经纬度/海拔/形态/输出
        city: (document.getElementById('dates-city')?.value || '').trim() || undefined,
        anchor_lat: (function(){ var v = document.getElementById('dates-anchor-lat'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        anchor_lng: (function(){ var v = document.getElementById('dates-anchor-lng'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        altitude_min: (function(){ var v = document.getElementById('dates-alt-min'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        altitude_max: (function(){ var v = document.getElementById('dates-alt-max'); return v && v.value !== '' ? parseFloat(v.value) : undefined; })(),
        pace_profile: (document.getElementById('dates-pace-profile')?.value || 'shape'),
    };
}

// 调用API生成
async function generate(mode, data) {
    showMessage('正在生成...', 'loading');
    disableButtons(true);

    try {
        const response = await fetch(`/api/generate/${mode}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });

        const result = await response.json();

        if (!response.ok) {
            throw new Error(result.error || '生成失败');
        }

        currentJobId = result.job_id;
        showResults(result);
        showMessage(`生成完成！共 ${result.total_files} 个文件`, 'success');
        if (window.refreshLogIfVisible) window.refreshLogIfVisible();

    } catch (error) {
        showMessage('生成失败: ' + error.message, 'error');
        currentJobId = null;
    } finally {
        disableButtons(false);
    }
}

// 显示结果
function showResults(result) {
    const section = document.getElementById('results-section');
    const tbody = document.getElementById('results-body');
    const downloadBtn = document.getElementById('download-btn');
    const reportBtn = document.getElementById('report-btn');
    const submitBtn = document.getElementById('direct-submit-btn');
    lastGenResult = result;  // 直接上传时复用最近一次生成参数

    tbody.innerHTML = result.files.map(f => `
        <tr>
            <td>${f.date}</td>
            <td>${f.distance_km.toFixed(2)} km</td>
            <td>${f.pace_min_per_km.toFixed(2)} min/km</td>
            <td>${formatDuration(f.duration_seconds)}</td>
            <td>${f.calories}</td>
        </tr>
    `).join('');

    section.classList.add('show');
    downloadBtn.disabled = false;

    // 完整报告：生成了 HTML 报告才点亮「查看完整报告」（GUI 内嵌，不用下载找浏览器）
    if (reportBtn) {
        reportBtn.disabled = !(result.report_html || (result.report_path || ''));
        reportBtn.onclick = () => openReportModal(result);
    }
    // 直接上传：任何生成完成都可发起（fail-closed，Y 确认才真传）
    if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.onclick = () => directUpload();
    }

    // 新一轮结果从顶部展示，并将结果块平滑带入视野 (#49)
    const scrollBox = section.querySelector('.results-scroll');
    if (scrollBox) scrollBox.scrollTop = 0;
    section.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

// 格式化时长
function formatDuration(seconds) {
    const mins = Math.floor(seconds / 60);
    const secs = Math.round(seconds % 60);
    return `${mins}分${secs}秒`;
}

// 在 GUI 内打开完整报告（模态框 iframe，可看总信息+阶段配速+逐点曲线，对照官方）
async function openReportModal(result) {
    const modal = document.getElementById('report-modal');
    const frame = document.getElementById('report-frame');
    if (!modal || !frame) return;

    frame.textContent = '加载报告中...';
    modal.style.display = 'flex';
    modal.dataset.open = 'true';

    let html = result && result.report_html;
    if (!html && result && result.job_id) {
        try {
            const r = await fetch(`/api/report/${encodeURIComponent(result.job_id)}`);
            const j = await r.json();
            html = j.html || '';
        } catch (e) {
            html = '';
        }
    }
    if (!html) {
        frame.innerHTML = '<div style="padding:24px;text-align:center;color:#888;">本次生成未出报告（勾选「生成后弹出完整报告」或 CLI --report 后可点进看）</div>';
        return;
    }
    frame.innerHTML = '';
    const ifr = document.createElement('iframe');
    ifr.className = 'report-iframe';
    ifr.srcdoc = html;
    ifr.style.width = '100%';
    ifr.style.height = '100%';
    ifr.style.border = 'none';
    frame.appendChild(ifr);
}

// 直接上传：登录→参考记录（手动 rrid 优先/空=自动达标）→生成同口径点位→
// 自检+数据合理性校验→Y 确认才真提交（fail-closed，数据不符拒传）
async function directUpload() {
    if (!lastGenResult) {
        showMessage('请先生成一条数据', 'error');
        return;
    }
    // 取当前激活的生成模式（A daily / B total / C single / D dates），
    // 让 直接上传 用对应模式的城市/经纬度/时长/配速形态，而不总是 C
    const _activeMode = (function () {
        const el = document.querySelector('.mode-content.active');
        const m = el && el.id ? el.id.replace('-mode', '') : '';
        return m || 'single';
    })();
    const _p = (id) => { const el = document.getElementById(id); return el ? el : null; };
    const _cityEl = _p(_activeMode + '-city') || _p('single-city');
    const _latEl  = _p(_activeMode + '-anchor-lat') || _p('single-anchor-lat');
    const _lngEl  = _p(_activeMode + '-anchor-lng')  || _p('single-anchor-lng');
    const _profEl = _p(_activeMode + '-pace-profile') || _p('single-pace-profile');
    const phone = prompt('账号手机号：', '');
    if (!phone) return;
    const password = prompt('账号密码：', '');
    if (!password) return;

    const preset = (document.getElementById('single-device-preset') || {}).value || 'android_redmi';
    const refEl = document.getElementById('single-ref');
    const durEl = _p(_activeMode + '-duration-min') || _p('single-duration-min');

    const ok = confirm('直接上传将真实落到该账号（运动世界校园）\n数据不符会拒传（fail-closed）\n确认上传？');
    if (!ok) return;

    showMessage('上传中（登录→校验→提交）...', 'loading');
    try {
        const _city = (_cityEl && _cityEl.value || '').trim();
        const _lat  = (_latEl  && _latEl.value  !== '' ? parseFloat(_latEl.value)  : undefined);
        const _lng  = (_lngEl  && _lngEl.value  !== '' ? parseFloat(_lngEl.value)  : undefined);
        const body = {
            phone, password,
            track_id: (document.getElementById('track-select') || {}).value || 'iceland_loop',
            date: lastGenResult.files && lastGenResult.files[0] ? lastGenResult.files[0].date : '',
            distance: lastGenResult.files && lastGenResult.files[0] ? lastGenResult.files[0].distance_km : 0,
            duration_min: durEl && durEl.value ? parseFloat(durEl.value) : undefined,
            start_time: (document.getElementById('single-start-time') || {}).value || '07:00',
            device_preset: preset,
            ref_rrid: (refEl && refEl.value || '').trim(),
            city: _city || '冰岛',
            anchor_lat: _lat,
            anchor_lng: _lng,
            pace_profile: (_profEl && _profEl.value) || 'shape',
            altitude_min: (_p(_activeMode + '-alt-min')||{}).value || undefined,
            altitude_max: (_p(_activeMode + '-alt-max')||{}).value || undefined,
            confirm: true
        };
        // 多日生成 → 逐天批量上传（/api/submit-all）；单条 → /api/submit
        const _multi = lastGenResult.files && lastGenResult.files.length > 1;
        const _endpoint = _multi ? '/api/submit-all' : '/api/submit';
        if (_multi) body.job_id = lastGenResult.job_id;
        const r = await fetch(_endpoint, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        const j = await r.json();
        if (!r.ok) {
            showMessage('上传失败: ' + (j.error || r.status), 'error');
            return;
        }
        if (_multi) {
            // 批量：逐天结果汇总
            const okN = j.ok_count ?? 0, tot = j.total ?? 0;
            if (j.ok) showMessage('批量上传成功: ' + (j.message || ('已传 ' + okN + '/' + tot + ' 天')) + (j.dry_run ? '（dry-run 未真传）' : ''), j.dry_run ? 'loading' : 'success');
            else if (j.dry_run) showMessage('批量 dry-run（未真传）: ' + (j.message || ''), 'loading');
            else {
                const stopped = (j.items || []).find(it => it.stopped);
                showMessage('批量部分完成: ' + okN + '/' + tot + ' 天' + (stopped ? '（' + stopped.date + ' 被拦停止）' : ''), 'error');
            }
        } else {
            if (j.ok) {
                showMessage('上传成功: ' + (j.message || ''), 'success');
            } else if (j.dry_run) {
                showMessage('dry-run（未提交）: ' + (j.message || ''), 'loading');
            } else {
                showMessage('已拦截: ' + (j.blocked_reason || j.message || ''), 'error');
            }
        }
        if (window.refreshLogIfVisible) window.refreshLogIfVisible();
    } catch (e) {
        showMessage('上传请求异常: ' + e.message, 'error');
    }
}

// 下载文件
function downloadFiles() {
    if (!currentJobId) return;
    window.location.href = `/api/download/${currentJobId}`;
}

// 显示消息
function showMessage(text, type) {
    const msg = document.getElementById('message');
    msg.textContent = text;
    msg.className = `message ${type} show`;

    if (type !== 'loading') {
        setTimeout(() => {
            msg.classList.remove('show');
        }, 5000);
    }
}

// 禁用/启用按钮
function disableButtons(disabled) {
    document.querySelectorAll('button[type="submit"]').forEach(btn => {
        btn.disabled = disabled;
    });
    document.getElementById('download-btn').disabled = disabled;
}




// ============================================================
// 观察层（只读）：登录会话 + 记录/详情/学期/排行/违规/日志
// 凭据仅存 localStorage（本账号自用），服务端按手机号复用进程会话；
// 所有接口不可用时安全降级为空，不阻塞生成页。
// ============================================================

const OBS_STORE_KEY = 'codex007_obs_creds';

function obsCreds() {
    try { return JSON.parse(localStorage.getItem(OBS_STORE_KEY) || '{}'); }
    catch (e) { return {}; }
}
function obsSaveCreds(c) {
    localStorage.setItem(OBS_STORE_KEY, JSON.stringify(c));
}
function obsClearCreds() {
    localStorage.removeItem(OBS_STORE_KEY);
}
function obsParams(extra) {
    const c = obsCreds();
    const p = new URLSearchParams();
    if (c.phone) p.set('phone', c.phone);
    if (c.password) p.set('password', c.password);
    for (const [k, v] of Object.entries(extra || {})) if (v !== undefined && v !== '') p.set(k, v);
    return p.toString();
}
async function obsFetch(url, opts) {
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
    return data;
}
function obsSetState(el, ok, text) {
    el.textContent = text;
    el.className = 'obs-state ' + (ok ? 'ok' : (text === '未登录' ? '' : 'bad'));
}

async function initObserve() {
    // tab 切换
    document.querySelectorAll('.obs-tab').forEach(tab => {
        tab.addEventListener('click', () => {
            document.querySelectorAll('.obs-tab').forEach(t => t.classList.remove('active'));
            document.querySelectorAll('.obs-view').forEach(v => v.hidden = true);
            tab.classList.add('active');
            document.getElementById('obs-' + tab.dataset.obs).hidden = false;
            // 日志 tab：打开即自动拉取并进入 3s 轮询（操作后自动更新，无需手点刷新）
            stopLogAuto();
            if (tab.dataset.obs === 'log') {
                _logActive = true;
                obsLoadLog();
                _logTimer = setInterval(obsLoadLog, 3000);
            } else {
                _logActive = false;
            }
            // 记录 tab：已登录则自动拉一次记录列表 + 恢复上次选中的详情（刷新不丢）
            if (tab.dataset.obs === 'records') {
                const _c = obsCreds ? obsCreds() : {};
                if (_c && _c.phone) {
                    obsLoadRecords().then(() => {
                        if (_lastDetailRrid) obsLoadDetail(_lastDetailRrid);
                    });
                }
            }
            // 学期 / 违规 tab：已登录则自动拉一次（刷新/重开不丢，无需手点刷新）
            if (tab.dataset.obs === 'semester') {
                const _c2 = obsCreds ? obsCreds() : {};
                if (_c2 && _c2.phone) obsLoadSemester();
            }
            if (tab.dataset.obs === 'cheat') {
                const _c3 = obsCreds ? obsCreds() : {};
                if (_c3 && _c3.phone) obsLoadCheat();
            }
        });
    });
    // 操作完成（生成/上传/识别/应用/重置）后：若日志 tab 当前可见则立即刷新，
    // 否则下次打开日志 tab 时由 obsLoadLog 拉取最新。
    window.refreshLogIfVisible = function() { if (_logActive) obsLoadLog(); };

    // 登录 / 退出
    document.getElementById('obs-login-btn').addEventListener('click', async () => {
        const phone = document.getElementById('obs-phone').value.trim();
        const password = document.getElementById('obs-password').value;
        const state = document.getElementById('obs-state');
        const logoutBtn = document.getElementById('obs-logout-btn');
        if (!phone || !password) { obsSetState(state, false, '需手机号+密码'); return; }
        logoutBtn.disabled = true;
        state.textContent = '登录中…';
        try {
            const data = await obsFetch('/api/observe/login', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ phone, password })
            });
            obsSaveCreds({ phone, password });
            obsSetState(state, true, '已登录 ' + (data.uid || ''));
            logoutBtn.disabled = false;
            refreshObserveAll();
        } catch (e) {
            obsSetState(state, false, '登录失败：' + e.message);
        }
    });
    document.getElementById('obs-logout-btn').addEventListener('click', async () => {
        const c = obsCreds();
        if (c.phone) {
            let serverOk = false;
            try {
                const r = await obsFetch('/api/observe/logout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ phone: c.phone }) });
                serverOk = r.server_logout === true;
            } catch (e) { /* 忽略 */ }
            obsClearCreds();
            document.getElementById('obs-logout-btn').disabled = true;
            obsSetState(document.getElementById('obs-state'), true,
                (serverOk ? '✓ 已彻底登出（服务端在线已清）' : '⚠ 已退出本地（服务端登出未确认）') + '；设备指纹保留');
            return;
        }
        obsClearCreds();
        document.getElementById('obs-logout-btn').disabled = true;
        obsSetState(document.getElementById('obs-state'), false, '未登录');
        document.querySelectorAll('.obs-empty').forEach(el => {}); // no-op
    });

    // 各刷新按钮
    document.getElementById('obs-records-refresh').addEventListener('click', obsLoadRecords);
    const _useBtn = document.getElementById('obs-records-use-btn');
    if (_useBtn) _useBtn.addEventListener('click', obsUseSelectedRecords);
    document.getElementById('obs-semester-refresh').addEventListener('click', obsLoadSemester);
    document.getElementById('obs-rank-refresh').addEventListener('click', obsLoadRank);
    document.getElementById('obs-cheat-refresh').addEventListener('click', obsLoadCheat);
    document.getElementById('obs-log-refresh').addEventListener('click', obsLoadLog);
    // 日志自动轮询状态（tab 打开时每 3s 拉一次，操作后即时刷新）
    let _logActive = false;
    let _logTimer = null;
    function stopLogAuto() {
        if (_logTimer) { clearInterval(_logTimer); _logTimer = null; }
    }
    // 设备信息 tab：打开时拉当前设备身份 + 预填外壳/随机/应用/恢复默认/识别
    document.querySelectorAll('.obs-tab[data-obs="device"]').forEach(tab => {
        tab.addEventListener('click', () => { loadDeviceInfo(); });
    });
    if (document.getElementById('dev-random-btn')) document.getElementById('dev-random-btn').addEventListener('click', devRandomize);
    if (document.getElementById('dev-apply-btn')) document.getElementById('dev-apply-btn').addEventListener('click', devApplyShell);
    if (document.getElementById('dev-reset-btn')) document.getElementById('dev-reset-btn').addEventListener('click', devResetDefaults);
// 「识别我的真机」→ detectMyDevice（下拉框列全部设备 + 本地历史，优先顶部登录态）
if (document.getElementById('dev-detect-btn')) document.getElementById('dev-detect-btn').addEventListener('click', detectMyDevice);
    if (document.getElementById('dev-save-profile-btn')) document.getElementById('dev-save-profile-btn').addEventListener('click', devSaveProfile);
    // UUID 选项：刷新（拉本机+历史设备）/ 套用所选 / 下拉变更同步手输框
    if (document.getElementById('dev-uuid-refresh')) document.getElementById('dev-uuid-refresh').addEventListener('click', devRefreshUuid);
    if (document.getElementById('dev-uuid-apply')) document.getElementById('dev-uuid-apply').addEventListener('click', devApplyUuid);
    const _uuidSel0 = document.getElementById('dev-uuid-select');
    if (_uuidSel0) _uuidSel0.addEventListener('change', () => {
        const cu = document.getElementById('dev-uuid-custom');
        if (cu) cu.value = _uuidSel0.value;
        devApplyUuid();
    });
    // 打开设备 tab：预拉 本机+历史 设备 填 UUID 下拉
    document.querySelectorAll('.obs-tab').forEach(_t0 => _t0.addEventListener('click', () => {
        if (_t0.dataset.obs === 'device') devRefreshUuid();
    }));

    // 恢复已存凭据
    const c = obsCreds();
    if (c.phone) {
        document.getElementById('obs-phone').value = c.phone;
        document.getElementById('obs-password').value = c.password || '';
        obsSetState(document.getElementById('obs-state'), true, '已登录 ' + c.phone);
        document.getElementById('obs-logout-btn').disabled = false;
        // 启动时已登录：记录 tab 是默认可见视图，自动拉一次记录 + 恢复上次详情
        // （刷新/重开页面后停在记录 tab 也不再是空表、详情不丢）
        obsLoadRecords().then(() => { if (_lastDetailRrid) obsLoadDetail(_lastDetailRrid); });
        // 学期 / 违规 也一并预拉（切到对应 tab 直接有数据，刷新不丢）
        obsLoadSemester();
        obsLoadCheat();
    }
}

function refreshObserveAll() {
    obsLoadRecords(); obsLoadSemester(); obsLoadCheat();
}

async function obsLoadRecords() {
    const body = document.getElementById('obs-records-body');
    body.innerHTML = '<tr><td colspan="8" class="obs-empty">拉取中…</td></tr>';
    try {
        const rows = await obsFetch('/api/observe/records?' + obsParams());
        if (!rows || !rows.length) { body.innerHTML = '<tr><td colspan="8" class="obs-empty">记录为空或接口不可用</td></tr>'; return; }
        obsRecordsCache = rows;
        body.innerHTML = rows.map(r => {
            const t = fmtObsTime(r.startTime);
            const pace = obsPace(r.totalDis, r.totalTime);
            const dur = obsDur(r.totalTime);
            return `<tr data-rrid="${r.rrid}"><td class="obs-rec-chk"><input type="checkbox" class="obs-rec-pick" data-rrid="${r.rrid}"></td><td>${t}</td><td>${Math.round(r.totalDis||0)}</td><td>${dur}</td><td>${pace}</td><td>${r.avgStepFreq||0}</td><td>${r.complete?'是':'否'}</td><td>${r.rrid}</td></tr>`;
        }).join('');
        body.querySelectorAll('tr[data-rrid]').forEach(tr => {
            // 点整行查详情；点复选框只勾选（不触发详情）
            tr.addEventListener('click', (ev) => {
                if (ev.target && ev.target.classList && ev.target.classList.contains('obs-rec-pick')) return;
                obsLoadDetail(parseInt(tr.dataset.rrid, 10));
            });
        });
        // 勾选变化 → 更新「用所选作参考」按钮态
        const useBtn = document.getElementById('obs-records-use-btn');
        const allChk = document.getElementById('obs-records-select-all');
        const refreshSel = () => {
            const picked = body.querySelectorAll('.obs-rec-pick:checked');
            if (useBtn) useBtn.disabled = picked.length === 0;
            if (allChk) allChk.checked = picked.length > 0 && picked.length === body.querySelectorAll('.obs-rec-pick').length;
        };
        body.querySelectorAll('.obs-rec-pick').forEach(c => c.addEventListener('change', refreshSel));
        if (allChk) {
            allChk.onchange = () => {
                body.querySelectorAll('.obs-rec-pick').forEach(c => c.checked = allChk.checked);
                refreshSel();
            };
        }
        refreshSel();
    } catch (e) {
        body.innerHTML = '<tr><td colspan="8" class="obs-empty">拉取失败：' + escapeHtml(e.message) + '</td></tr>';
    }
}

// 记录列表缓存（供「用所选作参考」拉详情同步城市/经纬度/海拔）
let obsRecordsCache = [];
// 上次选中的记录 rrid（存 localStorage，刷新/重开后进「记录」tab 自动恢复详情）
const LAST_DETAIL_KEY = 'codex007_last_detail_rrid';
let _lastDetailRrid = 0;
try { _lastDetailRrid = parseInt(localStorage.getItem(LAST_DETAIL_KEY) || '0', 10) || 0; } catch (e) { _lastDetailRrid = 0; }
function _rememberDetailRrid(rrid) {
    _lastDetailRrid = rrid;
    try { localStorage.setItem(LAST_DETAIL_KEY, String(rrid)); } catch (e) { /* 忽略 */ }
}

// 用勾选的一条/多条记录作参考：拉每条详情，把 城市/经纬度/海拔 同步进全局 device_profile
// + 回填当前生成表单（C 的 ref 填主 rrid；城市/经纬度/海拔走全局 ABCD 跟随）
async function obsUseSelectedRecords() {
    const picked = Array.from(document.querySelectorAll('.obs-rec-pick:checked')).map(c => parseInt(c.dataset.rrid, 10));
    const hint = document.getElementById('obs-records-use-hint');
    if (!picked.length) return;
    if (hint) hint.textContent = '同步中…';
    try {
        // 逐条拉详情（取第一条的城市/经纬度/海拔；rrid 列表作参考）
        let city = '', lat = '', lng = '', altMin = '', altMax = '';
        for (const rrid of picked.slice(0, 3)) {
            if (city && lat && lng) break;
            const d = await obsFetch('/api/observe/records/' + rrid + '?' + obsParams());
            if (!d) continue;
            // 官方详情字段（Neko 对齐，带常见别名兜底）
            const _num = (k) => { const v = d[k]; return (v === undefined || v === null || v === '') ? '' : String(v); };
            if (!city)  city  = _num('city') || _num('address') || _num('district') || '';
            if (!lat)   lat   = _num('latitude') || _num('lat') || _num('glat') || _num('gLat') || _num('startLat') || '';
            if (!lng)   lng   = _num('longitude') || _num('lng') || _num('lon') || _num('glon') || _num('gLng') || _num('startLng') || '';
            const _ascent = _num('totalAscent') || _num('ascent') || _num('ascend') || '';
            if (!altMin && _ascent !== '') {
                // 爬升 → 海拔区间下限/上限近似（无绝对海拔时，用爬升作区间宽度提示）
                altMax = _ascent;
            }
            const _eleMin = _num('eleMin') || _num('altitudeMin') || _num('ele_min') || '';
            const _eleMax = _num('eleMax') || _num('altitudeMax') || _num('ele_max') || '';
            if (_eleMin) altMin = _eleMin;
            if (_eleMax) altMax = _eleMax;
        }
        // 同步进全局 device_profile（ABCD 跟随）+ 回填 C 表单
        const payload = {
            city: city || undefined,
            anchor_lat: lat || undefined,
            anchor_lng: lng || undefined,
            altitude_min: altMin || undefined,
            altitude_max: altMax || undefined,
            ref_rrid: String(picked.join(',')),
        };
        await obsFetch('/api/device-profile', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload) });
        _devSyncToForm({});
        // 回填 C 的参考 rrid（手动选记录，不再自动达标）
        const refEl = document.getElementById('single-ref');
        if (refEl) refEl.value = picked.join(',');
        if (hint) hint.textContent = '√ 已用 ' + picked.length + ' 条记录同步（城市=' + (city || '留空') + '，经纬度=' + ((lat && lng) ? lat + ',' + lng : '留空') + '，海拔=' + ((altMin||altMax) ? (altMin||'') + '~' + (altMax||'') : '留空') + '）';
        if (window.refreshLogIfVisible) window.refreshLogIfVisible();
    } catch (e) {
        if (hint) hint.textContent = '× 同步失败：' + e.message;
    }
}

async function obsLoadDetail(rrid) {
    const box = document.getElementById('obs-record-detail');
    box.hidden = false;
    box.innerHTML = '<div>拉取详情 rrid=' + rrid + ' …</div>';
    _rememberDetailRrid(rrid);
    try {
        // 登录态检查：没账号/密码就拉不到（详情接口带凭据）
        const creds = obsCreds ? obsCreds() : { phone: '' };
        if (!creds.phone) {
            box.innerHTML = '<div class="obs-empty">未登录账号，无法拉取详情（先在「观察」栏登录）</div>';
            return;
        }
        const d = await obsFetch('/api/observe/records/' + rrid + '?' + obsParams());
        if (!d || !Object.keys(d).length) {
            box.innerHTML = '<div class="obs-empty">该记录详情为空（可能无轨迹点数据，或服务端该记录字段缺失）</div>';
            return;
        }
        const km = (v) => (v ? (v/1000).toFixed(2) + ' km' : '-');
        let html = '<div class="detail-grid">'
            + '<span><span class="k">距离</span> ' + km(d.totalDis) + '</span>'
            + '<span><span class="k">有效里程</span> ' + km(d.validDis) + '</span>'
            + '<span><span class="k">时长</span> ' + obsDur(d.totalTime) + '</span>'
            + '<span><span class="k">卡路里</span> ' + (d.calorie ?? '-') + '</span>'
            + '<span><span class="k">功率</span> ' + (d.avgPower ?? '-') + '</span>'
            + '<span><span class="k">步数</span> ' + (d.totalSteps ?? '-') + '</span>'
            + '<span><span class="k">步频</span> ' + (d.avgStepFreq ?? '-') + '</span>'
            + '<span><span class="k">爬升</span> ' + (d.totalAscent ?? '-') + '</span>'
            + '<span><span class="k">配速区间</span> ' + (d.speedBottom ?? '-') + '~' + (d.speedTop ?? '-') + '</span>'
            + '<span><span class="k">地址</span> ' + escapeHtml(d.address || '-') + '</span>'
            + '<span><span class="k">状态</span> ' + escapeHtml(d.statusInfo || '-') + '</span>'
            + '<span><span class="k">开始</span> ' + fmtObsTime(d.startTime) + '</span>'
            + '<span><span class="k">uuid</span> ' + escapeHtml(d.uuid || '') + '</span>'
            + '</div>';
        if (Array.isArray(d.reasonList) && d.reasonList.length) {
            html += '<div style="margin-top:8px;color:var(--text-3)">达标判定</div>' + d.reasonList.map(it =>
                `<div class="${it.complete?'reason-ok':'reason-bad'}">${it.complete?'√':'×'} ${escapeHtml(it.reason||'')}</div>`
            ).join('');
        }
        box.innerHTML = html;
    } catch (e) {
        box.innerHTML = '<div class="obs-empty">详情拉取失败：' + escapeHtml(e.message) + '</div>';
    }
}

async function obsLoadSemester() {
    const body = document.getElementById('obs-semester-body');
    body.innerHTML = '<div class="obs-empty">拉取中…</div>';
    try {
        const s = await obsFetch('/api/observe/semester?' + obsParams());
        if (!s || Object.keys(s).length === 0) { body.innerHTML = '<div class="obs-empty">学期数据不可用</div>'; return; }
        let html = '<div>学期：' + escapeHtml(s.sname || '?') + '</div>'
            + '<div>有效次数：' + (s.semesterValidCount||0) + ' / ' + (s.semesterCount||0) + '</div>'
            + '<div>有效里程：' + ((s.semesterValidDis||0)/1000).toFixed(2) + ' km（总 ' + ((s.semesterDis||0)/1000).toFixed(2) + ' km）</div>';
        if (s.personal) html += '<div style="margin-top:8px;color:var(--text-3)">个人完成度</div><pre style="margin:0;font-size:11px">' + escapeHtml(JSON.stringify(s.personal, null, 2).slice(0, 800)) + '</pre>';
        body.innerHTML = html;
    } catch (e) {
        body.innerHTML = '<div class="obs-empty">学期拉取失败：' + escapeHtml(e.message) + '</div>';
    }
}

async function obsLoadRank() {
    const body = document.getElementById('obs-rank-body');
    const kind = document.getElementById('obs-rank-kind').value;
    const type = document.getElementById('obs-rank-type').value;
    const sort = document.getElementById('obs-rank-sort').value;
    const gender = document.getElementById('obs-rank-gender').value;
    const date = document.getElementById('obs-rank-date').value.trim();
    body.innerHTML = '<tr><td colspan="3" class="obs-empty">拉取中…</td></tr>';
    try {
        const rows = await obsFetch('/api/observe/rank?' + obsParams({ kind, type, sort, gender, date }));
        if (!rows || !rows.length) { body.innerHTML = '<tr><td colspan="3" class="obs-empty">排行不可用或为空</td></tr>'; return; }
        body.innerHTML = rows.map(r => `<tr><td>${r.sort}</td><td>${escapeHtml(r.name||'')}</td><td>${(r.length||0).toFixed(2)}</td></tr>`).join('');
    } catch (e) {
        body.innerHTML = '<tr><td colspan="3" class="obs-empty">排行拉取失败：' + escapeHtml(e.message) + '</td></tr>';
    }
}

async function obsLoadCheat() {
    const body = document.getElementById('obs-cheat-body');
    body.innerHTML = '<div class="obs-empty">自查中…</div>';
    try {
        const c = await obsFetch('/api/observe/cheat?' + obsParams());
        if (!c.available) { body.innerHTML = '<div class="obs-empty">自查接口不可用</div>'; return; }
        if (c.clean) body.innerHTML = '<div class="clean">自查：干净（self=null）</div>';
        else body.innerHTML = '<div class="marked">已被标记：' + escapeHtml(c.reason || '（无原因）') + '</div>';
    } catch (e) {
        body.innerHTML = '<div class="obs-empty">自查失败：' + escapeHtml(e.message) + '</div>';
    }
}

async function obsLoadLog() {
    const body = document.getElementById('obs-log-body');
    body.innerHTML = '<span class="obs-logline plain">拉取中…</span>';
    try {
        const d = await obsFetch('/api/observe/log?lines=2000');
        if (!d.available) { body.innerHTML = '<span class="obs-logline plain">desktop.log 不存在（仅桌面版生成）</span>'; return; }
        const lines = d.lines || [];
        body.innerHTML = lines.map(l => '<span class="obs-logline ' + l.kind + '">' + escapeHtml(l.text || '') + '</span>').join('');
        body.scrollTop = body.scrollHeight; // 粘底
    } catch (e) {
        body.innerHTML = '<span class="obs-logline err">日志拉取失败：' + escapeHtml(e.message) + '</span>';
    }
}

// ---- 设备信息 tab（对齐 Neko「设备信息」：集中管设备指纹 · UUID 恒定）----
let _devLoaded = false;
async function loadDeviceInfo() {
    const presetSel = document.getElementById('dev-preset');
    if (presetSel && presetSel.options.length <= 1) {
        try {
            const d = await obsFetch('/api/device-info');
            ['android_redmi','ios_iphone15','ios_iphone14','ios_iphone13mini','android_xiaomi13','android_oppo']
                .filter(n => (d.presets || []).includes(n))
                .forEach(n => {
                    const o = document.createElement('option');
                    o.value = n;
                    o.textContent = n.replace(/^android_/,'Android · ').replace(/^ios_iphone/,'iOS · iPhone ');
                    presetSel.appendChild(o);
                });
            const o = document.createElement('option'); o.value='custom'; o.textContent='自定义外壳（手输）'; presetSel.appendChild(o);
            if (document.getElementById('dev-ledger')) document.getElementById('dev-ledger').textContent = d.ledger_dir || '';
            _devLoaded = true;
        } catch (e) { /* 静默 */ }
    }
    // B1：拉全局设备配置回填（外壳/城市/海拔/参考/形态/输出）+ E1：账号 scope device_id
    try {
        const c = (typeof obsCreds === 'function') ? obsCreds() : { phone: '' };
        const q = c.phone ? ('?phone=' + encodeURIComponent(c.phone)) : '';
        const p = await obsFetch('/api/device-profile' + q);
        const set = (id, v) => { const el = document.getElementById(id); if (el && v !== undefined && v !== null) el.value = v; };
        const custom = p.device_preset === 'custom';
        set('dev-preset', custom ? 'custom' : (p.device_preset || 'android_redmi'));
        set('dev-shell-model', p.shell_model || '');
        set('dev-shell-brand', p.shell_brand || '');
        set('dev-shell-osver', p.shell_osver || '');
        set('dev-shell-ppixel', p.shell_ppixel || '');
        set('dev-shell-lpixel', p.shell_lpixel || '');
        set('dev-city', p.city || '冰岛');
        set('dev-alt-min', p.altitude_min || '');
        set('dev-alt-max', p.altitude_max || '');
        set('dev-ref', p.ref_rrid || '');
        set('dev-pace-min', p.pace_min || '');
        set('dev-pace-max', p.pace_max || '');
        set('dev-pace-profile', p.pace_profile || 'shape');
        set('dev-outfmt', p.output_format || 'fit');
        set('dev-weight', p.weight_kg || '68');
        set('dev-anchor-lat', p.anchor_lat || '');
        set('dev-anchor-lng', p.anchor_lng || '');
        // UUID 选项：回填已保存的自定义 device_id（识别/手输/下拉 任一来源）
        const _uuidBackfill = p.device_custom || '';
        const _cu = document.getElementById('dev-uuid-custom');
        if (_cu) _cu.value = _uuidBackfill;
        // UUID 上传形态：回填（raw/lower/neko，默认 raw）
        const _uf = document.getElementById('dev-uuid-form');
        if (_uf) _uf.value = p.device_id_form || 'raw';
        // E1：设备 id 跟当前登录账号走（没登录=全局默认）
        const didEl = document.getElementById('dev-device-id');
        if (didEl) {
            const did = p.device_id_account || (p.device_id || '');
            didEl.textContent = (did || '').slice(0, 8) + '…' + (c.phone ? '（账号 ' + c.phone.slice(0,3) + '）' : '（默认）');
        }
        const fileEl = document.getElementById('dev-device-file');
        if (fileEl) fileEl.textContent = c.phone ? ('~/.codex007/.codex007-device-id-<sha8>(' + c.phone.slice(0,3) + '…)') : ('~/.codex007/.codex007-device-id');
    } catch (e) { /* 静默 */ }
}
// 收集设备 tab 当前编辑值 → 发往后端保存全局配置
function _devCollectProfile() {
    const gv = (id) => { const el = document.getElementById(id); return el ? (el.value || '').trim() : ''; };
    const plat = _devPlatform();
    const preset = gv('dev-preset') || 'android_redmi';
    const custom = preset === 'custom';
    // UUID：手输 > 下拉选中 > single 识别框（优先级从高到低）
    const _uuidSel = gv('dev-uuid-select') || gv('dev-uuid-custom') || gv('single-device-custom');
    return {
        platform: plat,
        device_preset: preset,
        device_custom: _uuidSel,
        shell_model: custom ? gv('dev-shell-model') : '',
        shell_brand: custom ? gv('dev-shell-brand') : '',
        shell_osver: custom ? gv('dev-shell-osver') : '',
        shell_ppixel: custom ? gv('dev-shell-ppixel') : '',
        shell_lpixel: custom ? gv('dev-shell-lpixel') : '',
        city: gv('dev-city') || '冰岛',
        altitude_min: gv('dev-alt-min'),
        altitude_max: gv('dev-alt-max'),
        ref_rrid: gv('dev-ref'),
        pace_min: gv('dev-pace-min'),
        pace_max: gv('dev-pace-max'),
        pace_profile: gv('dev-pace-profile') || 'shape',
        output_format: gv('dev-outfmt') || 'fit',
        weight_kg: gv('dev-weight'),
        anchor_lat: gv('dev-anchor-lat'),
        anchor_lng: gv('dev-anchor-lng'),
        device_id_form: gv('dev-uuid-form') || 'raw',
    };
}
// B1：保存全局配置（A/B/C/D 共用）+ 回填 single 表单
async function devSaveProfile() {
    const resEl = document.getElementById('dev-save-result');
    const payload = _devCollectProfile();
    try {
        const j = await obsFetch('/api/device-profile', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload) });
        _devSyncToForm(payload);
        if (resEl) {
            if (j && j.location_ok) {
                resEl.textContent = '√ 已保存全局配置（A·B·C·D 共用，UUID 不变，城市+经纬度已配置）';
            } else {
                resEl.textContent = '√ 已保存，但 ' + ((j && j.location_warning) || '城市/经纬度未配置，真提交会被拦截');
            }
        }
        if (window.refreshLogIfVisible) window.refreshLogIfVisible();
    } catch (e) { if (resEl) resEl.textContent = '× ' + e.message; }
}
function _devPlatform() {
    const r = document.querySelector('input[name="dev-platform"]:checked');
    return r ? r.value : 'android';
}
async function devRandomize() {
    const resEl = document.getElementById('dev-detect-result');
    try {
        const d = await obsFetch('/api/device-info/random', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ platform: _devPlatform() }) });
        if (d.model) {
            document.getElementById('dev-shell-model').value = d.model;
            document.getElementById('dev-shell-brand').value = d.brand || '';
            document.getElementById('dev-shell-osver').value = d.os_version || '';
            document.getElementById('dev-shell-ppixel').value = d.physic_pixel || '';
            document.getElementById('dev-shell-lpixel').value = d.logic_pixel || '';
            document.getElementById('dev-preset').value = 'custom';
        }
        if (resEl) resEl.textContent = d.note || '已随机';
    } catch (e) { if (resEl) resEl.textContent = '× ' + e.message; }
}
// 把设备信息栏的外壳/城市/海拔/参考/形态回填到「生成表单」single 区，供 A/B/C/D 复用
function _devSyncToForm() {
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.value = v; };
    const custom = (document.getElementById('dev-preset')||{}).value === 'custom';
    set('single-device-preset', custom ? 'custom' : ((document.getElementById('dev-preset')||{}).value || 'android_redmi'));
    // 自定义外壳（系统/机型/品牌）统一在「设备信息」全局 tab 配置；C 单文件模式不再手输外壳。
    // 这里只把 preset=custom 同步过去，外壳细节由后端 device_profile 提供。
    // 保存全局配置后，把全局值回显到单文件生成表单（所见即所得：
    // 配速区间/城市/海拔/参考/形态/输出 同步过去，生成时后端 _merge_global_profile
    // 也用同一份全局值，前后端一致）
    set('single-city', document.getElementById('dev-city') ? document.getElementById('dev-city').value : '冰岛');
    set('single-alt-min', document.getElementById('dev-alt-min') ? document.getElementById('dev-alt-min').value : '');
    set('single-alt-max', document.getElementById('dev-alt-max') ? document.getElementById('dev-alt-max').value : '');
    set('single-ref', document.getElementById('dev-ref') ? document.getElementById('dev-ref').value : '');
    set('single-pace-min', document.getElementById('dev-pace-min') ? document.getElementById('dev-pace-min').value : '');
    set('single-pace-max', document.getElementById('dev-pace-max') ? document.getElementById('dev-pace-max').value : '');
    set('single-pace-profile', document.getElementById('dev-pace-profile') ? document.getElementById('dev-pace-profile').value : 'shape');
    set('single-output-format', document.getElementById('dev-outfmt') ? document.getElementById('dev-outfmt').value : 'fit');
    set('single-weight', document.getElementById('dev-weight') ? document.getElementById('dev-weight').value : '');
    set('single-anchor-lat', document.getElementById('dev-anchor-lat') ? document.getElementById('dev-anchor-lat').value : '');
    set('single-anchor-lng', document.getElementById('dev-anchor-lng') ? document.getElementById('dev-anchor-lng').value : '');
    // 识别到的 device_id：全局 tab 识别后回显到 C 的自定义输入框（可选粘用）
    const _dc = document.getElementById('single-device-custom');
    if (_dc && custom) { /* 保留已有值，不覆盖 */ }

    // B1：城市/经纬度/海拔/形态 同步回显到 A(daily)/B(total)/D(dates)，
    // 让「设备信息」全局配置一改，ABCD 四个生成模式都跟随（所见即所得）
    const _city = document.getElementById('dev-city') ? document.getElementById('dev-city').value : '冰岛';
    const _lat = document.getElementById('dev-anchor-lat') ? document.getElementById('dev-anchor-lat').value : '';
    const _lng = document.getElementById('dev-anchor-lng') ? document.getElementById('dev-anchor-lng').value : '';
    const _altMin = document.getElementById('dev-alt-min') ? document.getElementById('dev-alt-min').value : '';
    const _altMax = document.getElementById('dev-alt-max') ? document.getElementById('dev-alt-max').value : '';
    const _prof = document.getElementById('dev-pace-profile') ? document.getElementById('dev-pace-profile').value : 'shape';
    ['daily','total','dates'].forEach(prefix => {
        set(prefix + '-city', _city);
        set(prefix + '-anchor-lat', _lat);
        set(prefix + '-anchor-lng', _lng);
        set(prefix + '-alt-min', _altMin);
        set(prefix + '-alt-max', _altMax);
        set(prefix + '-pace-profile', _prof);
    });
}
async function devApplyShell() {
    _devSyncToForm();
    const resEl = document.getElementById('dev-detect-result');
    if (resEl) resEl.textContent = '√ 外壳已应用到生成表单（A·B·C·D 复用，UUID 不变）';
    if (window.refreshLogIfVisible) window.refreshLogIfVisible();
}
// 一键恢复默认：外壳=android_redmi、城市=冰岛、海拔=留空自动、参考=自动、形态=shape、输出=FIT
function devResetDefaults() {
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.value = v; };
    set('single-device-preset', 'android_redmi');
    set('single-device-custom', '');
    set('single-city', '冰岛');
    set('single-alt-min', ''); set('single-alt-max', '');
    set('single-ref', '');
    set('single-pace-profile', 'shape');
    set('single-output-format', 'fit');
    const p = document.getElementById('dev-preset'); if (p) p.value = 'android_redmi';
    ['dev-shell-model','dev-shell-brand','dev-shell-osver','dev-shell-ppixel','dev-shell-lpixel'].forEach(id => set(id, ''));
    set('dev-pace-min', ''); set('dev-pace-max', '');
    _devSyncToForm();
    const resEl = document.getElementById('dev-detect-result');
    if (resEl) resEl.textContent = '√ 已恢复默认（Android·红米 / 冰岛 / 海拔自动 / 参考自动 / 前快中慢末冲 / FIT）';
    if (window.refreshLogIfVisible) window.refreshLogIfVisible();
}
async function devDetectReal() {
    const resEl = document.getElementById('dev-detect-result');
    const c = (typeof obsCreds === 'function') ? obsCreds() : { phone:'', password:'' };
    if (!c.phone) { if (resEl) resEl.textContent = '请先在顶部登录账号'; return; }
    if (resEl) resEl.textContent = '识别中…';
    try {
        const d = await obsFetch('/api/detect-device?phone=' + encodeURIComponent(c.phone) + '&password=' + encodeURIComponent(c.password || '') );
        if (d.ok && d.count > 0) {
            const dev = d.devices[0];
            const custom = document.getElementById('single-device-custom'); if (custom) custom.value = dev.device_id || '';
            // 同步填「UUID 选项」手输框 + 下拉，让用户直接选用识别到的真机 UUID
            const cu = document.getElementById('dev-uuid-custom'); if (cu) cu.value = dev.device_id || '';
            devFillUuidSelect(d.devices);
            if (resEl) resEl.textContent = '√ 识别到 ' + d.count + ' 台设备：' + (dev.device_name||dev.device_id||'') + '（已填入自定义 device_id）';
        } else if (d.ok) {
            if (resEl) resEl.textContent = '已登录，但未拉到设备列表（接口不可用或无设备）';
        } else {
            if (resEl) resEl.textContent = '× ' + (d.error || '识别失败');
            _obsDetectFailed('识别失败：' + (d.error || '账号不可登录'));
        }
    } catch (e) {
        if (resEl) resEl.textContent = '× ' + e.message;
        _obsDetectFailed('识别异常：' + e.message);
        if (window.refreshLogIfVisible) window.refreshLogIfVisible();
    }
}
// 识别失败/异常：同步打回顶部登录态为「未登录」并清空 记录/学期/违规 数据区，
// 让用户明白 全部数据空白 = 未登录，而不是 数据没了
function _obsDetectFailed(msg) {
    try {
        if (typeof obsClearCreds === 'function') obsClearCreds();
        const st = document.getElementById('obs-state');
        if (st) { st.textContent = msg; st.className = 'obs-state bad'; }
        ['obs-records-list','obs-semester-info','obs-cheat-list'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.innerHTML = '<div class="obs-empty">' + escapeHtml(msg) + '</div>';
        });
        ['obs-records-body','obs-semester-body','obs-cheat-body','obs-rank-body'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.innerHTML = '<div class="obs-empty">' + escapeHtml(msg) + '</div>';
        });
    } catch (e) { /* 静默降级 */ }
}
// 把 识别到的设备 填进「UUID 选项」下拉（真机 device_id 可选用）
function devFillUuidSelect(devices) {
    const sel = document.getElementById('dev-uuid-select');
    if (!sel) return;
    const cur = sel.value;
    sel.innerHTML = '<option value="">不指定（用本机恒定 UUID）</option>';
    (devices || []).forEach(d => {
        if (!d || !d.device_id) return;
        const o = document.createElement('option');
        o.value = d.device_id;
        const tag = d.source === 'local_history' ? '历史' : (d.source === 'local_persisted' ? '本机' : '识别');
        o.textContent = '[' + tag + '] ' + (d.device_name || d.platform || '设备') + ' ' + d.device_id.slice(0, 8) + '…';
        sel.appendChild(o);
    });
    if (cur) sel.value = cur;
}
// 刷新 UUID 下拉：拉 本机 + 历史 设备（不登录也能列）
async function devRefreshUuid() {
    try {
        const h = await obsFetch('/api/device-history');
        devFillUuidSelect(h.devices || []);
    } catch (e) { /* 静默 */ }
}
// 套用所选 UUID：下拉或手输 任一 都写进 dev-uuid-custom，保存全局配置 即生效
function devApplyUuid() {
    const sel = document.getElementById('dev-uuid-select');
    const cu = document.getElementById('dev-uuid-custom');
    const resEl = document.getElementById('dev-detect-result');
    const val = (sel && sel.value) ? sel.value : (cu ? cu.value.trim() : '');
    if (cu) cu.value = val;
    if (resEl) resEl.textContent = val ? '√ 已套用 UUID ' + val.slice(0, 8) + '…（保存全局配置后生效）' : '× 未选择 UUID（将用本机恒定 UUID）';
    if (window.refreshLogIfVisible) window.refreshLogIfVisible();
}

// ---- helpers ----
function fmtObsTime(ms) {
    if (!ms) return '-';
    const d = new Date(ms);
    if (isNaN(d.getTime())) return '-';
    const p = (n) => String(n).padStart(2, '0');
    return d.getFullYear() + '-' + p(d.getMonth()+1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
}
function obsDur(sec) {
    sec = sec || 0;
    const h = Math.floor(sec/3600), m = Math.floor((sec%3600)/60), s = sec%60;
    const p = (n) => String(n).padStart(2, '0');
    return h + ':' + p(m) + ':' + p(s);
}
function obsPace(totalDis, totalTime) {
    if (!totalDis || !totalTime) return '-';
    const p = totalTime / (totalDis/1000);
    return Math.floor(p/60) + ':' + String(Math.round(p%60)).padStart(2, '0');
}
function escapeHtml(s) {
    return String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
}
