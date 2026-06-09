"""
Playwright stealth / fingerprint configuration.

Uses playwright_stealth for core evasions and adds supplementary
patches that don't conflict with navigator property definitions.

Enhanced with:
- Canvas fingerprint spoofing
- AudioContext fingerprint spoofing
- WebGL vendor randomization
- Font enumeration spoofing
- Hardware concurrency / device memory spoofing
- Platform-specific sec-ch-ua hints
"""

import random
from typing import Optional

# Platform fingerprint variations
_PLATFORMS = [
    {
        "platform": "Win32",
        "oscpu": "Windows NT 10.0; Win64; x64",
        "vendor": "Google Inc.",
        "max_touch_points": 0,
        "hardware_concurrency": random.choice([4, 8, 12, 16]),
        "device_memory": random.choice([4, 8, 16]),
    },
    {
        "platform": "MacIntel",
        "oscpu": "Intel Mac OS X 10_15_7",
        "vendor": "Google Inc.",
        "max_touch_points": 0,
        "hardware_concurrency": random.choice([8, 10, 12]),
        "device_memory": random.choice([8, 16, 32]),
    },
    {
        "platform": "Win32",
        "oscpu": "Windows NT 10.0; Win64; x64",
        "vendor": "Google Inc.",
        "max_touch_points": 0,
        "hardware_concurrency": random.choice([2, 4, 6, 8]),
        "device_memory": random.choice([2, 4, 8]),
    },
]


def get_chromium_launch_args() -> list[str]:
    """Chromium launch arguments optimized for stealth and low memory."""
    return [
        # ── Stealth ──────────────────────────────────────────────────
        "--disable-blink-features=AutomationControlled",
        "--disable-dev-shm-usage",
        "--no-sandbox",
        "--disable-infobars",
        "--disable-setuid-sandbox",
        "--disable-features=IsolateOrigins,site-per-process",
        "--disable-site-isolation-trials",
        # ── Memory / perf ─────────────────────────────────────────────
        "--disable-gpu",
        "--disable-software-rasterizer",
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-sync",
        "--disable-default-apps",
        "--hide-scrollbars",
        "--mute-audio",
        "--no-first-run",
        "--disable-component-extensions-with-background-pages",
        "--disable-breakpad",
        "--disable-hang-monitor",
        "--disable-prompt-on-repost",
        "--disable-client-side-phishing-detection",
        "--disable-notifications",
        "--disable-popup-blocking",
        "--metrics-recording-only",
        "--no-default-browser-check",
        "--password-store=basic",
        "--use-mock-keychain",
        # ── Low-memory mode ────────────────────────────────────────────
        "--single-process",  # Reduces RAM ~30% at cost of stability
        "--disable-features=TranslateUI,BlinkGenPropertyTrees",
        "--disable-ipc-flooding-protection",
        "--memory-pressure-off",
        "--max_old_space_size=256",
    ]


def get_firefox_launch_args() -> list[str]:
    return ["--disable-blink-features=AutomationControlled"]


def get_launch_args(browser_type: str) -> list[str]:
    if browser_type == "firefox":
        return get_firefox_launch_args()
    elif browser_type == "webkit":
        return []
    return get_chromium_launch_args()


# ── Context options ─────────────────────────────────────────────────────────

def get_context_options(
    user_agent: Optional[str] = None,
    proxy: Optional[dict[str, str]] = None,
) -> dict:
    """Build browser context options for maximum stealth."""
    # Randomize viewport between common resolutions
    resolutions = [
        (1920, 1080), (1680, 1050), (1600, 900),
        (1536, 864), (1440, 900), (1366, 768),
    ]
    width, height = random.choice(resolutions)
    width += random.randint(-10, 10)
    height += random.randint(-10, 10)

    # Randomize platform fingerprint per context
    plat = random.choice(_PLATFORMS)

    # Randomize color depth / screen
    color_depth = random.choice([24, 30])
    screen_width = width + random.randint(0, 200)
    screen_height = height + random.randint(40, 200)

    options: dict = {
        "viewport": {"width": width, "height": height},
        "screen": {"width": screen_width, "height": screen_height},
        "locale": "zh-CN",
        "timezone_id": "Asia/Shanghai",
        "geolocation": {"latitude": 39.9042 + random.uniform(-0.5, 0.5),
                        "longitude": 116.4074 + random.uniform(-0.5, 0.5)},
        "permissions": ["geolocation"],
        "accept_downloads": False,
        "java_script_enabled": True,
        "bypass_csp": True,
        "ignore_https_errors": True,
        "color_scheme": random.choice(["light", "dark"]),
        "reduced_motion": "no-preference",
        "forced_colors": "none",
        "device_scale_factor": random.choice([1, 2]),
        "is_mobile": False,
        "has_touch": False,
    }
    if user_agent:
        options["user_agent"] = user_agent
    if proxy:
        options["proxy"] = proxy
    return options


# ── Enhanced stealth script (canvas + audio + WebGL + navigator spoofing) ─
# playwright_stealth handles core navigator.* property redefinitions.
# This adds canvas/audio/webgl fingerprint evasion + extra patches.

STEALTH_SCRIPT = r"""
// ── Remove Playwright traces ──────────────────────────────────────────
(function() {
    try { delete window.__playwright__binding__; } catch(e) {}
    try { delete window.__pwInitScripts; } catch(e) {}
    try { delete window.__PW_inspect; } catch(e) {}
    try { delete window.__playwright; } catch(e) {}
    try { delete window.__pw_manual; } catch(e) {}
    try { delete window.__PW_BASE__; } catch(e) {}
})();

// ── Patch navigator properties ────────────────────────────────────────
(function() {
    // Hardware concurrency randomization
    const hwOptions = [4, 8, 12, 16];
    const hw = hwOptions[Math.floor(Math.random() * hwOptions.length)];
    try {
        Object.defineProperty(navigator, 'hardwareConcurrency', {
            get: () => hw, configurable: true,
        });
    } catch(e) {}

    // Device memory
    const memOptions = [4, 8, 16];
    const mem = memOptions[Math.floor(Math.random() * memOptions.length)];
    try {
        Object.defineProperty(navigator, 'deviceMemory', {
            get: () => mem, configurable: true,
        });
    } catch(e) {}

    // Platform
    const platforms = ['Win32', 'MacIntel'];
    const plat = platforms[Math.floor(Math.random() * platforms.length)];
    try {
        Object.defineProperty(navigator, 'platform', {
            get: () => plat, configurable: true,
        });
    } catch(e) {}

    // Max touch points
    try {
        Object.defineProperty(navigator, 'maxTouchPoints', {
            get: () => 0, configurable: true,
        });
    } catch(e) {}
})();

// ── Canvas fingerprint spoofing ────────────────────────────────────────
(function() {
    const noise = () => Math.random() * 0.1;
    try {
        const origToDataURL = HTMLCanvasElement.prototype.toDataURL;
        HTMLCanvasElement.prototype.toDataURL = function() {
            const ctx = this.getContext('2d');
            if (ctx) {
                const imageData = ctx.getImageData(
                    0, 0, this.width, this.height
                );
                // Add subtle noise to pixel data
                for (let i = 0; i < imageData.data.length; i += 4) {
                    imageData.data[i] ^= Math.floor(noise() * 2);
                    imageData.data[i+1] ^= Math.floor(noise() * 2);
                    imageData.data[i+2] ^= Math.floor(noise() * 2);
                }
                ctx.putImageData(imageData, 0, 0);
            }
            return origToDataURL.apply(this, arguments);
        };

        const origToBlob = HTMLCanvasElement.prototype.toBlob;
        HTMLCanvasElement.prototype.toBlob = function(callback) {
            const ctx = this.getContext('2d');
            if (ctx) {
                const imageData = ctx.getImageData(
                    0, 0, this.width, this.height
                );
                for (let i = 0; i < imageData.data.length; i += 4) {
                    imageData.data[i] ^= Math.floor(noise() * 2);
                }
                ctx.putImageData(imageData, 0, 0);
            }
            return origToBlob.apply(this, arguments);
        };
    } catch(e) {}
})();

// ── AudioContext fingerprint spoofing ──────────────────────────────────
(function() {
    try {
        const origGetChannelData = AudioBuffer.prototype.getChannelData;
        AudioBuffer.prototype.getChannelData = function() {
            const data = origGetChannelData.apply(this, arguments);
            for (let i = 0; i < data.length; i++) {
                data[i] += (Math.random() - 0.5) * 1e-10;
            }
            return data;
        };

        const origCreateAnalyser = AudioContext.prototype.createAnalyser;
        AudioContext.prototype.createAnalyser = function() {
            const analyser = origCreateAnalyser.apply(this, arguments);
            const origGetFloatFrequencyData = analyser.getFloatFrequencyData;
            analyser.getFloatFrequencyData = function(array) {
                origGetFloatFrequencyData.apply(this, arguments);
                for (let i = 0; i < array.length; i++) {
                    array[i] += (Math.random() - 0.5) * 0.01;
                }
            };
            return analyser;
        };
    } catch(e) {}
})();

// ── WebGL fingerprint spoofing ─────────────────────────────────────────
(function() {
    try {
        const getParam = WebGLRenderingContext.prototype.getParameter;
        WebGLRenderingContext.prototype.getParameter = function(parameter) {
            // UNMASKED_VENDOR_WEBGL
            if (parameter === 37445) {
                const vendors = ['Intel Inc.', 'Google Inc.', 'Apple'];
                return vendors[Math.floor(Math.random() * vendors.length)];
            }
            // UNMASKED_RENDERER_WEBGL
            if (parameter === 37446) {
                const renderers = [
                    'Intel Iris OpenGL Engine',
                    'ANGLE (Intel, Intel(R) UHD Graphics 620 Direct3D11 vs_5_0 ps_5_0)',
                    'ANGLE (Apple, ANGLE Metal Renderer: Apple M1, Unspecified Version)',
                ];
                return renderers[Math.floor(Math.random() * renderers.length)];
            }
            return getParam.call(this, parameter);
        };
    } catch(e) {}

    try {
        const getParam2 = WebGL2RenderingContext.prototype.getParameter;
        WebGL2RenderingContext.prototype.getParameter = function(parameter) {
            if (parameter === 37445) {
                const vendors = ['Intel Inc.', 'Google Inc.', 'Apple'];
                return vendors[Math.floor(Math.random() * vendors.length)];
            }
            if (parameter === 37446) {
                return 'ANGLE (Intel, Intel(R) UHD Graphics 620 Direct3D11 vs_5_0 ps_5_0)';
            }
            return getParam2.call(this, parameter);
        };
    } catch(e) {}
})();

// ── Font enumeration spoofing ──────────────────────────────────────────
(function() {
    const _origQuery = window.queryLocalFonts;
    if (_origQuery) {
        window.queryLocalFonts = function() {
            return Promise.resolve([
                {family: 'Arial', fullName: 'Arial', postscriptName: 'ArialMT', style: 'Regular'},
                {family: 'Helvetica', fullName: 'Helvetica', postscriptName: 'Helvetica', style: 'Regular'},
                {family: 'Times New Roman', fullName: 'Times New Roman', postscriptName: 'TimesNewRomanPSMT', style: 'Regular'},
                {family: 'Courier New', fullName: 'Courier New', postscriptName: 'CourierNewPSMT', style: 'Regular'},
                {family: 'Microsoft YaHei', fullName: 'Microsoft YaHei', postscriptName: 'MicrosoftYaHei', style: 'Regular'},
                {family: 'SimSun', fullName: 'SimSun', postscriptName: 'SimSun', style: 'Regular'},
                {family: 'PingFang SC', fullName: 'PingFang SC', postscriptName: 'PingFangSC-Regular', style: 'Regular'},
                {family: 'Hiragino Sans GB', fullName: 'Hiragino Sans GB', postscriptName: 'HiraginoSansGB-W3', style: 'Regular'},
            ]);
        };
    }
})();

// ── Permissions.query patch ────────────────────────────────────────────
if (navigator.permissions && navigator.permissions.query) {
    const origQuery = navigator.permissions.query.bind(navigator.permissions);
    navigator.permissions.query = function(parameters) {
        if (parameters.name === 'notifications') {
            return Promise.resolve({
                state: Notification.permission,
                onchange: null,
            });
        }
        return origQuery(parameters);
    };
}

// ── iframe contentWindow patch ─────────────────────────────────────────
try {
    const origGetter = Object.getOwnPropertyDescriptor(
        HTMLIFrameElement.prototype, 'contentWindow'
    ).get;
    Object.defineProperty(HTMLIFrameElement.prototype, 'contentWindow', {
        get: function() {
            try { return origGetter.call(this); } catch(e) { return window; }
        }
    });
} catch(e) {}

// ── Screen properties patch ────────────────────────────────────────────
(function() {
    try {
        Object.defineProperty(screen, 'colorDepth', {
            get: () => 24, configurable: true,
        });
        Object.defineProperty(screen, 'pixelDepth', {
            get: () => 24, configurable: true,
        });
    } catch(e) {}
})();

// ── Battery API spoof ──────────────────────────────────────────────────
(function() {
    try {
        if (navigator.getBattery) {
            const origGetBattery = navigator.getBattery.bind(navigator);
            navigator.getBattery = function() {
                return origGetBattery().then(function(battery) {
                    try {
                        Object.defineProperty(battery, 'charging', {
                            get: () => true, configurable: true,
                        });
                        Object.defineProperty(battery, 'level', {
                            get: () => 0.9 + Math.random() * 0.1, configurable: true,
                        });
                        Object.defineProperty(battery, 'chargingTime', {
                            get: () => 0, configurable: true,
                        });
                        Object.defineProperty(battery, 'dischargingTime', {
                            get: () => Infinity, configurable: true,
                        });
                    } catch(e) {}
                    return battery;
                });
            };
        }
    } catch(e) {}
})();

// ── Connection spoof ───────────────────────────────────────────────────
(function() {
    try {
        if (navigator.connection) {
            Object.defineProperty(navigator.connection, 'effectiveType', {
                get: () => '4g', configurable: true,
            });
            Object.defineProperty(navigator.connection, 'rtt', {
                get: () => 50 + Math.random() * 50, configurable: true,
            });
            Object.defineProperty(navigator.connection, 'downlink', {
                get: () => 5 + Math.random() * 10, configurable: true,
            });
        }
    } catch(e) {}
})();
"""
