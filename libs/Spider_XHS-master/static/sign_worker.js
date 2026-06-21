#!/usr/bin/env node
/**
 * 签名生成工作进程 - Node.js 端
 *
 * 通过 stdin/stdout JSON 行协议与 Python 父进程通信。
 * 直接 require() 加载 Spider_XHS JS，Node.js 自动解析 crypto-js 依赖。
 *
 * 依赖: Spider_XHS-master/ 下需执行 npm install 安装 crypto-js
 *
 * 协议 (JSON Lines):
 *   输入 {"api":"...", "data":"...", "a1":"...", "method":"POST"}
 *   输出 {"xs":"...", "xt":123, "xs_common":"...", "xray_traceid":"..."}
 */

const path = require('path');
const readline = require('readline');

const STATIC_DIR = __dirname;

// ── 临时重定向 stdout 以避免 JS 初始化写入干扰 ──
const _origStdoutWrite = process.stdout.write;
var _stdoutBuffer = [];

process.stdout.write = function(chunk) {
    // 启动阶段先缓存，sign() 首次调用时再清空
    _stdoutBuffer.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk));
    return true;
};

// ── 加载 Spider_XHS 签名模块 ──
let xhs;
try {
    xhs = require(path.join(STATIC_DIR, 'xhs_main_260411.js'));
} catch (e) {
    process.stderr.write(
        'FATAL: Failed to load xhs_main_260411.js: ' + e.message + '\n'
    );
    process.exit(1);
}

// ── xhs_rap.js（懒加载，避免输出干扰） ──

let rapMod = null;
let rapLoadAttempted = false;

function lazyRequireRap() {
    if (rapLoadAttempted) return;
    rapLoadAttempted = true;
    try {
        rapMod = require(path.join(STATIC_DIR, 'xhs_rap.js'));
    } catch (_) {
        // rap 不可用，忽略
    }
}

function generateXrapParam(api, data) {
    lazyRequireRap();
    if (!rapMod || typeof rapMod.generate_x_rap_param !== 'function') return '';
    try {
        return String(rapMod.generate_x_rap_param(api, data || '', null));
    } catch (_) {
        return '';
    }
}

if (typeof xhs.get_request_headers_params !== 'function') {
    process.stderr.write(
        'FATAL: get_request_headers_params not found in loaded module\n'
    );
    process.exit(1);
}

// ── xhs_xray.js（可选） ──

let xrayTraceId = null;
try {
    const xrayMod = require(path.join(STATIC_DIR, 'xhs_xray.js'));
    if (typeof traceId === 'function') {
        xrayTraceId = traceId;
    } else if (xrayMod && typeof xrayMod.traceId === 'function') {
        xrayTraceId = xrayMod.traceId;
    }
} catch (_) {
    // xray 不可用，忽略
}

// ── 恢复 stdout ──
// 在第一次请求到来前清空缓存的初始化输出
function flushInitOutput() {
    if (!_stdoutBuffer) return;
    _stdoutBuffer = null;
}

// ── 主循环 ──

const rl = readline.createInterface({
    input: process.stdin,
    output: process.stdout,
    terminal: false,
});

rl.on('line', (line) => {
    // 首次收到请求时，丢弃初始化阶段缓存的 stdout 输出
    flushInitOutput();

    let result = {};
    try {
        const req = JSON.parse(line);

        const sig = xhs.get_request_headers_params(
            req.api,
            req.data || '',
            req.a1 || '',
            req.method || 'POST'
        );

        let rayId = '';
        if (xrayTraceId) {
            try {
                rayId = String(xrayTraceId());
            } catch (_) { /* ignore */ }
        }

        result = {
            xs: sig.xs,
            xt: sig.xt,
            xs_common: sig.xs_common,
            xray_traceid: rayId,
            x_rap_param: generateXrapParam(req.api, req.data || ''),
        };
    } catch (e) {
        result = { error: e.message };
    }
    // 恢复原始 stdout.write 用于输出 JSON
    process.stdout.write = _origStdoutWrite;
    process.stdout.write(JSON.stringify(result) + '\n');
});

// ── 退出处理 ──

process.on('SIGTERM', () => process.exit(0));
process.on('SIGINT', () => process.exit(0));
