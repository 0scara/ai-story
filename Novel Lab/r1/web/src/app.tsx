import { createRoot } from 'react-dom/client'
import { BrowserRouter, NavLink, Route, Routes } from 'react-router-dom'
import { BookOpen, Compass, LibraryBig, ListTodo, Settings as SettingsIcon } from 'lucide-react'
import { Shelf, Work } from './studio'
import { ImportWork } from './import-work'
import { Tasks } from './tasks'
import { Search } from './search'
import { Assets } from './assets'
import { AuthorPage } from './author'
import { Experiments } from './experiments'
import { Market } from './market'
import { ResearchHistory, ResearchJob } from './research'
import { CreativeJob, IdeaWorkbench } from './creative'
import { Knowledge, Settings } from './settings'
import './style.css'

export function Status({ error, children = '正在读取…' }: { error?: string; children?: React.ReactNode }) {
  return error ? <p className="error" role="alert">{error}</p> : <p className="muted">{children}</p>
}

const navigation = [
  { to: '/', title: '作品', Icon: BookOpen },
  { to: '/discover', title: '发现', Icon: Compass },
  { to: '/tasks', title: '创作任务', Icon: ListTodo },
  { to: '/knowledge', title: '知识库', Icon: LibraryBig },
]

function App() {
  return <BrowserRouter>
    <header className="topbar">
      <NavLink to="/" className="brand"><span aria-hidden="true">N</span><strong>Novel Lab</strong></NavLink>
      <nav aria-label="工作空间">
        {navigation.map(({ to, title, Icon }) => <NavLink key={to} to={to} end={to === '/'}>
          <Icon size={16} aria-hidden="true"/>{title}</NavLink>)}
      </nav>
      <Search/>
      <NavLink className="settings-link" to="/settings"><SettingsIcon size={16} aria-hidden="true"/>设置</NavLink>
    </header>
    <Routes>
      <Route path="/" element={<Shelf/>}/>
      <Route path="/works/import" element={<ImportWork/>}/>
      <Route path="/works/:projectId" element={<Work/>}/>
      <Route path="/works/:projectId/rolling" element={<Work planning/>}/>
      <Route path="/works/:projectId/feedback" element={<Work feedback/>}/>
      <Route path="/works/:projectId/facts" element={<Work facts/>}/>
      <Route path="/works/:projectId/:chapterId" element={<Work/>}/>
      <Route path="/works/:projectId/:chapterId/review" element={<Work review/>}/>
      <Route path="/discover" element={<Market/>}/>
      <Route path="/discover/reports" element={<ResearchHistory kind="market"/>}/>
      <Route path="/discover/ideas" element={<IdeaWorkbench/>}/>
      <Route path="/discover/sources/:sourceId" element={<Market/>}/>
      <Route path="/tasks" element={<Tasks/>}/>
      <Route path="/tasks/research" element={<ResearchHistory/>}/>
      <Route path="/tasks/research/:jobId" element={<ResearchJob/>}/>
      <Route path="/tasks/creative/:jobId" element={<CreativeJob/>}/>
      <Route path="/tasks/:taskId" element={<Tasks/>}/>
      <Route path="/knowledge" element={<Knowledge/>}/>
      <Route path="/knowledge/author" element={<AuthorPage/>}/>
      <Route path="/knowledge/corpus" element={<ResearchHistory kind="corpus"/>}/>
      <Route path="/knowledge/assets" element={<Assets/>}/>
      <Route path="/knowledge/assets/:assetId" element={<Assets/>}/>
      <Route path="/knowledge/experiments" element={<Experiments/>}/>
      <Route path="/knowledge/experiments/:experimentId" element={<Experiments/>}/>
      <Route path="/settings" element={<Settings/>}/>
      <Route path="*" element={<main className="page"><Status>找不到此页面</Status></main>}/>
    </Routes>
  </BrowserRouter>
}

createRoot(document.getElementById('root')!).render(<App/>)
