import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router';
import { AppProviders, createQueryClient } from './AppProviders';
import { AppRoutes } from './router/AppRoutes';

const rootElement = document.getElementById('root');
if (!rootElement) {
  throw new Error('缺少 #root 挂载节点');
}

const queryClient = createQueryClient();

createRoot(rootElement).render(
  <StrictMode>
    <AppProviders client={queryClient}>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </AppProviders>
  </StrictMode>,
);
