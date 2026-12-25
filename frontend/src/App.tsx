import { BrowserRouter, Route, Routes } from 'react-router-dom';
import AppLayout from './components/layout/AppLayout';
import { useEventStream } from './hooks/useEventStream';
import AssetsCenterPage from './pages/AssetsCenterPage';
import InboxAndBoardPage from './pages/InboxAndBoardPage';
import ProjectWorkbenchPage from './pages/ProjectWorkbenchPage';
import SettingsPage from './pages/SettingsPage';

function AppRoutes() {
  const { state, events } = useEventStream();
  return (
    <Routes>
      <Route element={<AppLayout streamState={state} />}>
        <Route path="/" element={<InboxAndBoardPage liveEvents={events} />} />
        <Route path="/projects/:projectId" element={<ProjectWorkbenchPage />} />
        <Route path="/assets" element={<AssetsCenterPage />} />
        <Route path="/settings" element={<SettingsPage />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  );
}
