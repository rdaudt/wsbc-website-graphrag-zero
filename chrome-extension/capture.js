export function readPublicAnswer() {
  if (location.origin !== 'https://aiwebsitesearch.online.worksafebc.com' ||
      location.pathname.toLowerCase() !== '/chat') {
    return { error: 'Open the WorkSafeBC AI Website Search tab first.' };
  }

  const thread = document.querySelector('#messagesContainer');
  const latestQuestion = Array.from(thread?.querySelectorAll('.user-message') ?? []).at(-1);
  const question = latestQuestion?.querySelector('.message-content')?.innerText.trim();
  if (!question) return { error: 'Submit a question in the WorkSafeBC tab first.' };
  if (question.length > 500) return { error: 'The local app supports questions up to 500 characters.' };

  let reply = latestQuestion.nextElementSibling;
  while (reply && !reply.matches('.assistant-message, .error-message, .user-message')) {
    reply = reply.nextElementSibling;
  }
  if (!reply || reply.matches('.typing-message, .user-message')) {
    return { error: 'Wait for the latest answer to finish, then click the extension again.' };
  }
  const body = reply.querySelector('.message-content');
  const answer = body?.innerText.trim();
  if (!answer || !reply.querySelector('.message-feedback[data-message-id]')) {
    return { error: answer || 'WorkSafeBC did not return a completed answer.' };
  }

  const citations = body.querySelectorAll('.answer-sources-list a[href]');
  const links = citations.length ? citations : body.querySelectorAll('a[href]');
  const sources = new Map();
  for (const link of links) {
    if (link.protocol !== 'https:' && link.protocol !== 'http:') continue;
    if (!sources.has(link.href)) {
      sources.set(link.href, { title: link.innerText.trim() || link.href, url: link.href });
    }
  }
  return { question, answer, sources: [...sources.values()] };
}
