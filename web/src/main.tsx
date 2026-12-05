import 'pretendard/dist/web/variable/pretendardvariable.css';
import '@astryxdesign/core/reset.css';
import '@astryxdesign/core/astryx.css';
import './themes/lemory/lemory.css';
import './styles/app.css';

import {StrictMode} from 'react';
import {createRoot} from 'react-dom/client';
import {App} from './app/App';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
