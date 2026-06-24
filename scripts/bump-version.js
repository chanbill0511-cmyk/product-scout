#!/usr/bin/env node
/**
 * 版本号自动递增脚本
 * 用法: node scripts/bump-version.js [major|minor|patch|build]
 * 
 * 构建时自动 patch+1，无需手动修改 package.json
 * 同时写入 VERSION 文件供 Electron 和打包脚本读取
 */
const fs = require('fs');
const path = require('path');

const pkgPath = path.join(__dirname, '..', 'package.json');
const versionPath = path.join(__dirname, '..', 'VERSION');
const pkg = JSON.parse(fs.readFileSync(pkgPath, 'utf-8'));

const type = process.argv[2] || 'patch';
const [major, minor, patch] = pkg.version.split('.').map(Number);

let newVersion;
switch (type) {
  case 'major':
    newVersion = `${major + 1}.0.0`;
    break;
  case 'minor':
    newVersion = `${major}.${minor + 1}.0`;
    break;
  case 'patch':
    newVersion = `${major}.${minor}.${patch + 1}`;
    break;
  case 'build':
    // 保留 patch 不变，追加 build 号
    const build = String(Date.now() % 100000);
    newVersion = `${major}.${minor}.${patch}-${build}`;
    break;
  default:
    console.error(`未知版本类型: ${type}，可选: major|minor|patch|build`);
    process.exit(1);
}

pkg.version = newVersion;
fs.writeFileSync(pkgPath, JSON.stringify(pkg, null, 2) + '\n');
fs.writeFileSync(versionPath, newVersion);

console.log(`版本号已更新: ${pkg.version} → ${newVersion}`);
console.log(`VERSION 文件已写入: ${newVersion}`);