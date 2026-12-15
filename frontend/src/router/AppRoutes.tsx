import { Route, Routes } from 'react-router';
import { MainLayout } from '../layouts/MainLayout';
import { ApprovalsPage } from '../pages/approvals/ApprovalsPage';
import { DashboardPage } from '../pages/DashboardPage';
import { IterationDetailPage } from '../pages/iterations/IterationDetailPage';
import { LoginPage } from '../pages/LoginPage';
import { NotFoundPage } from '../pages/NotFoundPage';
import { ProjectPage } from '../pages/projects/ProjectPage';
import { ProjectsPage } from '../pages/projects/ProjectsPage';
import { ServersPage } from '../pages/projects/ServersPage';
import { SettingsPage } from '../pages/settings/SettingsPage';
import { TasksPage } from '../pages/tasks/TasksPage';
import { RequireAdmin } from './RequireAdmin';
import { RequireAuth } from './RequireAuth';

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAuth />}>
        <Route element={<MainLayout />}>
          <Route index element={<DashboardPage />} />
          <Route path="projects" element={<ProjectsPage />} />
          <Route path="projects/:projectId" element={<ProjectPage />} />
          <Route path="iterations/:iterationId" element={<IterationDetailPage />} />
          <Route path="tasks" element={<TasksPage />} />
          <Route element={<RequireAdmin />}>
            <Route path="approvals" element={<ApprovalsPage />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="servers" element={<ServersPage />} />
          </Route>
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Route>
    </Routes>
  );
}
