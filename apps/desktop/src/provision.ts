/**
 * 首次启动自动部署（权聚）：把随安装包分发的业务技能、内置 Python 与可选 token 安装到用户目录，
 * 让客户装完即可用，无需手工拷文件或另装 Python。
 *
 * - 技能：resources/skills/* → ~/.agents/skills/*（用户级，全局生效；按应用版本打标记，升级自动刷新）
 * - Python：resources/python → ~/.agents/runtime/python（进程内加入 PATH，技能直接 `python` 即可）
 * - token：resources/qianfan.token → ~/.dsh/qianfan.token（600；目标已存在则不覆盖）
 */
import { app } from 'electron'
import { existsSync } from 'node:fs'
import { chmod, cp, mkdir, readFile, rm, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { delimiter, join } from 'node:path'

const SKILLS = ['document-batch-qa', 'idcard-merge-pdf', 'ocr-auto-rename']
const MARKER = '.quanju-provision.json'

interface ProvisionMarker {
  version?: string
  pythonBuild?: string
}

/** 首次启动（或应用升级后）把内置技能/Python/token 部署到用户目录；开发态跳过。 */
export async function provisionResources(): Promise<void> {
  if (!app.isPackaged) return
  const home = homedir()
  const resources = process.resourcesPath
  const skillsSource = join(resources, 'skills')
  const skillsTarget = join(home, '.agents', 'skills')
  const markerPath = join(skillsTarget, MARKER)

  let marker: ProvisionMarker = {}
  try {
    marker = JSON.parse(await readFile(markerPath, 'utf8')) as ProvisionMarker
  } catch {
    marker = {}
  }

  if (marker.version !== app.getVersion()) {
    if (existsSync(skillsSource)) {
      await mkdir(skillsTarget, { recursive: true })
      for (const name of SKILLS) {
        const source = join(skillsSource, name)
        if (!existsSync(source)) continue
        await cp(source, join(skillsTarget, name), { recursive: true, force: true })
      }
    }
  }

  // 内置 Python：解出到用户目录（Program Files 只读且 pip/缓存需要可写），再把目录塞进 PATH。
  const pythonSource = join(resources, 'python')
  const pythonTarget = join(home, '.agents', 'runtime', 'python')
  const pythonExe = process.platform === 'win32' ? join(pythonTarget, 'python.exe') : join(pythonTarget, 'bin', 'python3')
  const pythonMarker = await readFile(join(pythonSource, '.quanju-python.json'), 'utf8').catch(() => undefined)
  if (existsSync(pythonSource)) {
    const missing = !existsSync(pythonExe)
    if (missing || (pythonMarker !== undefined && marker.pythonBuild !== pythonMarker)) {
      await rm(pythonTarget, { recursive: true, force: true })
      await mkdir(join(home, '.agents', 'runtime'), { recursive: true })
      await cp(pythonSource, pythonTarget, { recursive: true, force: true })
      if (pythonMarker !== undefined) marker.pythonBuild = pythonMarker
    }
    if (existsSync(pythonExe)) {
      const path = process.env.PATH ?? ''
      if (!path.split(delimiter).includes(pythonTarget)) {
        process.env.PATH = `${pythonTarget}${delimiter}${path}`
      }
    }
  }

  await mkdir(skillsTarget, { recursive: true })
  await writeFile(markerPath, JSON.stringify({ ...marker, version: app.getVersion(), at: new Date().toISOString() }), 'utf8')

  const tokenSource = join(resources, 'qianfan.token')
  const tokenTarget = join(home, '.dsh', 'qianfan.token')
  if (existsSync(tokenSource) && !existsSync(tokenTarget)) {
    await mkdir(join(home, '.dsh'), { recursive: true })
    await cp(tokenSource, tokenTarget)
    await chmod(tokenTarget, 0o600).catch(() => undefined)
  }
}
