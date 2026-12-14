import { render, screen, within } from '@testing-library/react'
import { describe, expect, test } from 'vitest'
import { setApiRoutes } from '../test/stubs/app-sdk'
import { emptyBoard, teamOf } from '../test/fixtures'
import { TeamPage } from '../main'

const API = '/api/apps/rb1-team'

describe('组队预览', () => {
  test('the start form shows the roles by phase with gates and templates, the checks by when they run and the knowledge', async () => {
    setApiRoutes({ [`GET ${API}/board*`]: () => emptyBoard(), [`GET ${API}/team`]: () => teamOf() })
    render(<TeamPage pollMs={60_000} />)
    const pick = await screen.findByLabelText('组队预览')
    expect(within(pick).getAllByTestId('kt-pick-role').map((r) => r.dataset.key)).toEqual(['analyst', 'designer', 'tester', 'developer', 'reviewer'])
    const phases = within(pick).getByLabelText('按 AI-DLC 阶段').querySelectorAll('li')
    expect([...phases].map((li) => li.querySelector('.kt-pick-phase')?.textContent)).toEqual(['2 启动', '3 构建', '✓ 评审关卡'])
    const role = (k: string) => within(pick).getAllByTestId('kt-pick-role').find((r) => r.dataset.key === k)!
    expect(role('analyst')).toHaveTextContent('分析 · 人批准（需求冻结）robot-architect-agent')
    expect(role('tester')).not.toHaveTextContent('人批准')
    expect(role('reviewer')).toHaveAttribute('title', 'AI-DLC 专家 aidlc-architecture-reviewer-agent · 可写：只读')
    expect(within(pick).queryByTestId('kt-pick-missing')).toBeNull()
    const checks = within(pick).getAllByTestId('kt-pick-checks')
    expect(checks.map((c) => c.textContent)).toEqual(['上台架前buildstaticunitsizetracesbomfidelitytwin'])
    expect(within(checks[0]).getByText('build')).toHaveAttribute('title', '失败没写文件时交给开发 · 最多 3 轮')
    expect(within(pick).getByTestId('kt-pick-kb')).toHaveTextContent('知识库「rb1」：8 份文档 · 已同步')
  })

  test('a template without its file is marked on its roles, with the fix', async () => {
    setApiRoutes({ [`GET ${API}/board*`]: () => emptyBoard(), [`GET ${API}/team`]: () => teamOf(['robot-quality-agent']) })
    render(<TeamPage pollMs={60_000} />)
    const pick = await screen.findByLabelText('组队预览')
    const roles = within(pick).getAllByTestId('kt-pick-role')
    expect(roles.filter((r) => r.className.includes('is-absent')).map((r) => r.dataset.key)).toEqual(['tester'])
    expect(within(pick).getByTestId('kt-pick-missing')).toHaveTextContent('模板 robot-quality-agent 不在 ~/.kiro/agents：在场景文件夹里跑 bash setup.sh')
  })
})
