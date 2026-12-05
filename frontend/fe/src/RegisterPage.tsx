// ID の登録（/register/）。ID を登録するとできることのまとめと、ID を作る欄を1つの画面に置く（ユーザーの指示）。
// ダッシュボードのいちばん下の「ID を登録する」のリンク（ID なしのときだけ出す）から開く。
//
// ・ID を使わない利用が基本なので、ID を作る理由（できること）をここでまとめて見せる。
//   中身は「このアプリについて」の「ID と記録」と食い違わないようにする（GuidePage.tsx）
// ・作るのは「登録する」だけ（api.EnterAPI の action=create）。この画面は作るためのものなので、
//   /id/ のような「新規作成しますか？」の確認は挟まない。既にある ID なら、その誤りを出す
// ・ID をもう持っている人のために、/id/（ID で入る）へのリンクを置く
// ・ID で入っていれば、ダッシュボードへ戻す（App.tsx の RegisterRoute）

import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'

import { useMe } from './App'
import { ApiError, api } from './api'
import { useToast } from './toast'
import { usePageView } from './usePageView'

/** ID を登録するとできること。左が見出し、右が中身 */
const BENEFITS: [string, string][] = [
  ['自分の成績', 'ダッシュボードに総合正答率・直近の正答率・学習した日数・苦手分野・未着手の分野・分野別の正答率・直近14日の推移が出ます。'],
  ['plan&check', '試験日までの学習計画を立て、中分類ごとの合格を確かめながら進められます。'],
  ['記録が残る', '記録は ID に残ります。ブラウザを閉じたあとも、別の端末でも、ID を入れれば続きから使えます。'],
  ['問題メール', 'IPA の公開問題がメールで届きます。苦手な分野を重く選び、メールで答えた分も成績に残ります。'],
  ['合格の申告', '本番に合格したら申告して、みんなの集計の合格者数に加われます。'],
]

export function RegisterPage() {
  usePageView('register')
  const { setMe } = useMe()
  const toast = useToast()
  const navigate = useNavigate()
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const labelId = useId()

  useEffect(() => {
    input.current?.focus({ preventScroll: true })
  }, [])

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setSending(true)
    setError(null)
    try {
      const { message, ...next } = await api.enter(code, 'create')
      setMe(next)
      toast.show(message)
      navigate('/')
    } catch (e) {
      if (e instanceof ApiError && e.status === 400) setError(e.message)
      else toast.show((e as Error).message, { kind: 'danger' })
      setSending(false)
    }
  }

  return (
    <div className="fe-narrow">
      <section className="fe-section">
        <h2 className="fe-section-title">ID を登録するとできること</h2>
        <ul className="fe-card fe-benefits">
          {BENEFITS.map(([title, body]) => (
            <li key={title}>
              <strong>{title}</strong>
              <span>{body}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="fe-section">
        <h2 id={labelId} className="fe-section-title">ID を登録する</h2>
        <form className="fe-card" onSubmit={(e) => void submit(e)} noValidate>
          <input ref={input} className={`form-control${error ? ' is-invalid' : ''}`} maxLength={30}
                 aria-labelledby={labelId} aria-describedby={`${labelId}-rule`}
                 autoComplete="username" autoCapitalize="none" spellCheck={false}
                 value={code} onChange={(e) => setCode(e.target.value)} />
          {error && <div className="fe-field-error">{error}</div>}
          <ul id={`${labelId}-rule`} className="fe-muted small fe-register-rules">
            <li>半角の英小文字・数字・「_」「-」で、3〜30文字</li>
            <li>合言葉はありません。人と同じ ID は使わないでください</li>
            <li>いままで ID なしで解いた分は引き継がれません</li>
          </ul>
          <div className="fe-popup-actions">
            <button type="submit" className="btn btn-primary" disabled={sending || code.trim() === ''}>登録する</button>
          </div>
        </form>
        <div className="small mt-2">
          ID をお持ちの方は <Link to="/id/">ID で入る</Link>
        </div>
      </section>
    </div>
  )
}
