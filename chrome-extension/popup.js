import { readPublicAnswer } from './capture.js';

const status = document.querySelector('#status');

try {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id || !tab.url?.startsWith('https://aiwebsitesearch.online.worksafebc.com/')) {
    throw new Error('Open the WorkSafeBC AI Website Search tab first.');
  }
  const [{ result }] = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: readPublicAnswer,
  });
  if (result.error) throw new Error(result.error);

  const app = new URL('http://127.0.0.1:8000/');
  app.hash = new URLSearchParams({ publicAnswer: JSON.stringify(result) }).toString();
  await chrome.tabs.create({ url: app.href });
  window.close();
} catch (error) {
  status.textContent = error.message;
}
