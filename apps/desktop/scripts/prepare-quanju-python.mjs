/**
 * 构建期准备「权聚」内置 Python（仅 Windows 打包时执行）。
 *
 * 目标：客户电脑不需要预装 Python，装完权聚即可运行 document-batch-qa 等技能。
 * 做法：下载 Python 官方 embeddable 包 → 解开 → 打开 site-packages → 预装技能依赖
 * （Pillow、requests、openpyxl、PyMuPDF）→ 产物放 apps/desktop/packaging/quanju-python。
 *
 * 可用环境变量：
 *   DSH_QUANJU_PYTHON_VERSION  默认 3.12.8
 *   DSH_QUANJU_PYPI_INDEX      默认清华镜像
 *   DSH_QUANJU_SKIP_PYTHON=1   跳过（生成的安装包将要求客户自装 Python）
 */
import { execFile } from 'node:child_process'
import { existsSync } from 'node:fs'
import { mkdir, readFile, rm, writeFile } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'

const run = promisify(execFile)

const PYTHON_VERSION = process.env.DSH_QUANJU_PYTHON_VERSION ?? '3.12.8'
const PYPI_INDEX = process.env.DSH_QUANJU_PYPI_INDEX ?? 'https://pypi.tuna.tsinghua.edu.cn/simple'
const PACKAGES = ['Pillow', 'requests', 'openpyxl', 'PyMuPDF']
const MARKER = '.quanju-python.json'

const powershell = async (script) => {
  await run('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', script], {
    windowsHide: true,
    maxBuffer: 32 * 1024 * 1024,
  })
}

const quote = (value) => `'${String(value).replaceAll("'", "''")}'`

async function download(url, destination) {
  const response = await fetch(url, { redirect: 'follow' })
  if (!response.ok) throw new Error(`下载失败 ${response.status}: ${url}`)
  await writeFile(destination, Buffer.from(await response.arrayBuffer()))
}

/** 国内网络优先 npmmirror，失败再回退 python.org。 */
async function downloadFirst(urls, destination) {
  const failures = []
  for (const url of urls) {
    try {
      console.log(`[quanju-python] 下载 ${url}`)
      await download(url, destination)
      return
    } catch (error) {
      failures.push(`${url}: ${error instanceof Error ? error.message : String(error)}`)
    }
  }
  throw new Error(`Python 下载失败，请检查网络或设置代理：\n${failures.join('\n')}`)
}

export async function prepareQuanjuPython(target) {
  if (process.env.DSH_QUANJU_SKIP_PYTHON === '1') {
    console.log('[quanju-python] 已按 DSH_QUANJU_SKIP_PYTHON=1 跳过')
    return undefined
  }
  if (process.platform !== 'win32') {
    console.log('[quanju-python] 非 Windows 构建，跳过内置 Python')
    return undefined
  }

  const pythonExe = join(target, 'python.exe')
  const markerPath = join(target, MARKER)
  try {
    const marker = JSON.parse(await readFile(markerPath, 'utf8'))
    if (marker.version === PYTHON_VERSION && marker.packages?.join(',') === PACKAGES.join(',') && existsSync(pythonExe)) {
      console.log(`[quanju-python] 已存在 Python ${PYTHON_VERSION}，跳过`)
      return target
    }
  } catch {
    // 未准备过，继续
  }

  await rm(target, { recursive: true, force: true })
  await mkdir(target, { recursive: true })
  const zipPath = join(target, '..', 'quanju-python-embed.zip')
  const getPipPath = join(target, '..', 'quanju-get-pip.py')
  const url = `https://www.python.org/ftp/python/${PYTHON_VERSION}/python-${PYTHON_VERSION}-embed-amd64.zip`
  const mirrorUrl = `https://registry.npmmirror.com/-/binary/python/${PYTHON_VERSION}/python-${PYTHON_VERSION}-embed-amd64.zip`

  console.log(`[quanju-python] 准备 Python ${PYTHON_VERSION}`)
  await downloadFirst([mirrorUrl, url], zipPath)
  await powershell(`Expand-Archive -LiteralPath ${quote(zipPath)} -DestinationPath ${quote(target)} -Force`)

  // embeddable 包默认不加载 site-packages；取消注释 import site 后才能按普通 Python 使用。
  const pth = join(target, `python${PYTHON_VERSION.split('.').slice(0, 2).join('')}._pth`)
  if (existsSync(pth)) {
    const content = await readFile(pth, 'utf8')
    await writeFile(pth, content.replace(/^#\s*import site/m, 'import site'), 'utf8')
  }

  console.log('[quanju-python] 安装 pip')
  await downloadFirst([
    'https://bootstrap.pypa.io/get-pip.py',
    'https://raw.githubusercontent.com/pypa/get-pip/main/public/get-pip.py',
  ], getPipPath)
  await run(pythonExe, [getPipPath, '--no-warn-script-location', '--index-url', PYPI_INDEX], {
    cwd: target,
    windowsHide: true,
    maxBuffer: 32 * 1024 * 1024,
  })

  console.log(`[quanju-python] 安装依赖: ${PACKAGES.join(', ')}`)
  await run(pythonExe, ['-m', 'pip', 'install', '--no-warn-script-location', '--index-url', PYPI_INDEX, ...PACKAGES], {
    cwd: target,
    windowsHide: true,
    maxBuffer: 32 * 1024 * 1024,
  })

  await writeFile(markerPath, JSON.stringify({ version: PYTHON_VERSION, packages: PACKAGES, index: PYPI_INDEX }), 'utf8')
  await rm(zipPath, { force: true })
  await rm(getPipPath, { force: true })
  console.log('[quanju-python] 完成')
  return target
}

if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const target = process.argv[2] ?? join(import.meta.dirname, '..', 'packaging', 'quanju-python')
  prepareQuanjuPython(target).catch(error => {
    console.error('[quanju-python] 失败：', error)
    process.exitCode = 1
  })
}