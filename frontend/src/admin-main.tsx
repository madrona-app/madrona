import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import AdminApp from './AdminApp';
import { installErrorReporting } from './lib/errorLog';

// Errors that escape React and every handler go to Madrona's own error log.
installErrorReporting();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AdminApp />
  </StrictMode>,
);
