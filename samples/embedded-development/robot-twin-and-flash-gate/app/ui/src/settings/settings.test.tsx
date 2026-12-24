/**
 * 设置 (settings/SettingsView.tsx): the page reads `GET /settings`, sends only what the person changed, puts a field
 * back to the team file's value with 恢复默认, and says what the backend refused. It has no switch that lets the
 * board approve a flash or a test move (D5).
 */
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, test } from 'vitest'

import { apiCalls, setApiRoutes, StubApiError } from '../test/stubs/app-sdk'
import { parseView, searchOf } from '../nav'
import Rb1TeamApp from '../main'
import { SettingsView } from './SettingsView'
import type { SettingsPage } from '../types'

const API = '/api/apps/rb1-team'

const CONFIGS = {
  build: '~/workplace/rb1-team/server/build.toml',
  twin: '~/workplace/rb1-team/server/twin.toml',
  robot: '~/workplace/rb1-team/server/robot.toml',
}

const DIRECT: SettingsPage = {
  settings: {
    mode: 'direct',
    server_configs: { ...CONFIGS },
    twin_version: '',
    docker: { runner: '', host: '' },
  },
  defaults: {
    mode: 'direct',
    server_configs: { ...CONFIGS },
    twin_version: '',
    docker: { runner: '', host: '' },
  },
  release: null,
}

const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x)) as T

describe('设置', () => {
  test('?view=settings is a tab of its own, next to 评分卡', async () => {
    expect(parseView('?view=settings')).toEqual({ kind: 'settings' })
    expect(searchOf({ kind: 'settings' })).toBe('?view=settings')
    setApiRoutes({ [`GET ${API}/settings`]: () => clone(DIRECT) })
    render(<Rb1TeamApp pollMs={60_000} />)
    await userEvent.click(await screen.findByRole('tab', { name: '设置' }))
    expect(await screen.findByTestId('st-root')).toBeInTheDocument()
    expect(window.location.search).toBe('?view=settings')
    window.history.replaceState(null, '', '/')
  })

  test('every field starts from the team file, 保存 is off until something changes', async () => {
    setApiRoutes({ [`GET ${API}/settings`]: () => clone(DIRECT) })
    render(<SettingsView />)
    const mode = (await screen.findByLabelText('连接方式')) as HTMLSelectElement
    expect(mode.value).toBe('direct')
    expect((screen.getByLabelText('当前孪生版本（RB1_TWIN_VERSION）') as HTMLInputElement).value).toBe('')
    expect((screen.getByLabelText('Docker 命令') as HTMLInputElement).value).toBe('')
    // D5: no switch lets the board approve a flash or a test move
    expect(screen.queryByRole('checkbox')).toBeNull()
    expect(screen.getByTestId('st-approve')).toHaveTextContent('只在操作台 bench/console.py 上批准')
    expect(screen.getByTestId('st-save')).toBeDisabled()
    expect(screen.queryByTestId('st-release')).not.toBeInTheDocument() // direct mode reads no server configuration
    // nothing differs from the team file, so no field offers 恢复默认
    expect(screen.queryAllByRole('button', { name: '恢复默认' })).toHaveLength(0)
  })

  test('a change is sent as the whole settings object, and 恢复默认 puts the field back', async () => {
    const saved: unknown[] = []
    setApiRoutes({
      [`GET ${API}/settings`]: () => clone(DIRECT),
      [`POST ${API}/settings`]: (body) => {
        saved.push(body)
        const b = body as { settings: SettingsPage['settings'] }
        return { ok: true, settings: b.settings, defaults: clone(DIRECT.defaults), release: null }
      },
    })
    render(<SettingsView />)
    const host = (await screen.findByLabelText('Docker 主机')) as HTMLInputElement
    await userEvent.type(host, 'tcp://bench.example:2375')
    expect(screen.getByTestId('st-save')).toBeEnabled()
    await userEvent.click(screen.getByTestId('st-save'))
    await waitFor(() => expect(saved).toHaveLength(1))
    const want = { ...DIRECT.settings, docker: { runner: '', host: 'tcp://bench.example:2375' } }
    expect(saved[0]).toEqual({ settings: want })
    expect(await screen.findByTestId('st-saved')).toBeInTheDocument()
    // the saved value differs from the team file's, so the field offers 恢复默认 and it clears the field
    const field = host.closest('.st-field')!
    await userEvent.click(within(field as HTMLElement).getByRole('button', { name: '恢复默认' }))
    expect((screen.getByLabelText('Docker 主机') as HTMLInputElement).value).toBe('')
  })

  test('what the backend refuses is said and the page keeps the draft', async () => {
    setApiRoutes({
      [`GET ${API}/settings`]: () => clone(DIRECT),
      [`POST ${API}/settings`]: () => {
        throw new StubApiError(400, { error: '设置没存：「Docker 主机」要以 unix:// 开头', code: 'invalid_settings',
          problems: ['「Docker 主机」要以 unix:// 开头'] })
      },
    })
    render(<SettingsView />)
    await userEvent.type(await screen.findByLabelText('Docker 主机'), 'bench.example:2375')
    await userEvent.click(screen.getByTestId('st-save'))
    expect(await screen.findByTestId('st-error')).toHaveTextContent('要以 unix:// 开头')
    expect((screen.getByLabelText('Docker 主机') as HTMLInputElement).value).toBe('bench.example:2375')
    expect(screen.queryByTestId('st-saved')).not.toBeInTheDocument()
  })

  test('every field has an id of its own, not its translated label', async () => {
    // a label's text holds spaces (and an apostrophe in English), which an HTML id may not, and it changes with
    // the language: each field carries a written-out id instead, as the board_decides checkbox does
    setApiRoutes({ [`GET ${API}/settings`]: () => clone(DIRECT) })
    render(<SettingsView />)
    const twin = (await screen.findByLabelText('当前孪生版本（RB1_TWIN_VERSION）')) as HTMLInputElement
    expect(twin.id).toBe('st-twin-version')
    for (const [label, id] of [['build 服务器的配置文件', 'st-build-config'], ['twin 服务器的配置文件', 'st-twin-config'],
      ['robot 服务器的配置文件', 'st-robot-config'], ['Docker 主机', 'st-docker-host']]) {
      const field = screen.getByLabelText(label) as HTMLInputElement
      expect(field.id).toBe(id)
      expect(document.querySelector(`label[for="${id}"]`)).toHaveTextContent(label)
    }
  })

  test('the Docker command is marked security-relevant and the host says tcp:// is not encrypted', async () => {
    // from the review of #57: the runner runs with every check, and a tcp:// daemon gets the checks and the mounts
    setApiRoutes({ [`GET ${API}/settings`]: () => clone(DIRECT) })
    render(<SettingsView />)
    const runner = (await screen.findByLabelText('Docker 命令')) as HTMLInputElement
    expect(runner.closest('.st-field')!.querySelector('[data-testid="st-docker-runner-guard"]'))
      .toHaveTextContent('涉及安全')
    const host = screen.getByLabelText('Docker 主机').closest('.st-field') as HTMLElement
    expect(host).toHaveTextContent('tcp:// 不加密')
    expect(host.querySelector('.st-guard')).toBeNull()
  })

  test('a read that fails says so instead of an empty form', async () => {
    setApiRoutes({
      [`GET ${API}/settings`]: () => {
        throw new StubApiError(500, { error: '读不了团队配置', code: 'bad_team' })
      },
    })
    render(<SettingsView />)
    expect(await screen.findByRole('alert')).toHaveTextContent('读不了团队配置')
    expect(screen.queryByTestId('st-save')).not.toBeInTheDocument()
    expect(apiCalls.filter((c) => c.method === 'POST')).toHaveLength(0)
  })

  test('a stored setting the backend dropped is said, and a save that stores it again clears the note', async () => {
    // settings.json held a twin version that no longer passes; the team file's value is used, and the page says so
    const said = '「孪生版本」要写成 rb1-twin- 加 12 位十六进制（第 3B 项给出的版本）'
    setApiRoutes({
      [`GET ${API}/settings`]: () => ({ ...clone(DIRECT), dropped: [said] }),
      [`POST ${API}/settings`]: (body) => {
        const b = body as { settings: SettingsPage['settings'] }
        return { ok: true, settings: b.settings, defaults: clone(DIRECT.defaults), release: null, dropped: [] }
      },
    })
    render(<SettingsView />)
    const note = await screen.findByTestId('st-dropped')
    expect(note).toHaveTextContent('不再通过检查，现在用的是团队文件的默认值')
    expect(within(note).getByRole('listitem')).toHaveTextContent(said)
    await userEvent.type(screen.getByLabelText('当前孪生版本（RB1_TWIN_VERSION）'), 'rb1-twin-cc98108e344d')
    await userEvent.click(screen.getByTestId('st-save'))
    await waitFor(() => expect(screen.queryByTestId('st-dropped')).not.toBeInTheDocument())
  })

  test('with a dropped setting the page may be saved untouched, which takes it out of settings.json', async () => {
    // #68 review Y1: the dropped value comes back as the default, so the form is unchanged; the save must not be shut
    setApiRoutes({
      [`GET ${API}/settings`]: () => ({ ...clone(DIRECT), dropped: ['「孪生版本」不再通过检查'] }),
      [`POST ${API}/settings`]: (body) => {
        const b = body as { settings: SettingsPage['settings'] }
        return { ok: true, settings: b.settings, defaults: clone(DIRECT.defaults), release: null, dropped: [] }
      },
    })
    render(<SettingsView />)
    expect(await screen.findByTestId('st-dropped')).toHaveTextContent('保存后这几项会从 settings.json 里去掉、回到默认值')
    expect(screen.getByTestId('st-save')).toBeEnabled()
    await userEvent.click(screen.getByTestId('st-save'))
    await waitFor(() => expect(screen.queryByTestId('st-dropped')).not.toBeInTheDocument())
    expect(apiCalls.filter((c) => c.method === 'POST')).toHaveLength(1)
    expect(screen.getByTestId('st-save')).toBeDisabled()
  })
})
