# WorkSafeBC answer comparison

The first stakeholder session will use WorkSafeBC’s product-approved public AI search as the reference for an exploratory review of GraphRAG Zero. Stakeholders should be able to see whether both answers would give a reader the same understanding and next steps.

## Review flow

1. Enter a question in the existing app and use its search and answer controls with the selected retrieval mode.
2. Copy the same question and submit it in a fresh conversation in WorkSafeBC’s public AI search. Paste the public answer and any source URLs shown there into the comparison view.
3. Read the original question, both full answers, and each answer’s source links together. Use two columns on wide screens and stack the panels on narrow screens. Label each panel with its system name.
4. Select one rating and optionally add a sentence explaining the difference. Start with a handful of familiar questions, then let stakeholders try their own. Use the materially different pairs to guide the discussion.

| Rating | Meaning |
| --- | --- |
| Close | Both answers give the same practical guidance. Wording, structure, and citation selection may differ. |
| Mostly close | The main guidance agrees, with a missing detail or difference worth noting. |
| Materially different | A difference in a requirement, exception, deadline, or next step could change what the reader does. Also applies when one tool answers and the other reports insufficient evidence or declines to answer the question. |

## App behavior

Use the existing answer endpoint for GraphRAG Zero and display its answer, coverage status, and source links. Capture the question and retrieval mode used for that request so the app can associate the result with the right comparison. Keep the pasted public answer, its links, the rating, and the note in the current page session. For this pilot, reviewers can record examples they want to keep in their session notes.

Render pasted answers as text and make valid HTTP or HTTPS source URLs clickable. Allow the source list to be empty. Show the app’s existing failure or disabled status when GraphRAG Zero cannot run, and preserve any pasted content during a retry for the same question. If the public site fails to load or return a result, leave the comparison unrated. Distinguish technical failures from an answer that explicitly reports insufficient evidence.

Start a fresh comparison when a different question is submitted. A new GraphRAG answer or a change to either reviewed answer clears the previous rating and note so they remain tied to the answer pair actually reviewed.

## Acceptance checks

- Submit a question through the existing search and answer flow, copy it, paste a public answer with links, and verify that both panels show the full text and their respective sources.
- Confirm that all three ratings and the optional note work, including a comparison where one answer reports insufficient evidence.
- Confirm that errors and unavailable results are visible, a same-question retry preserves the public answer, and changing the submitted question clears the comparison.
- Check that both answers remain readable in the stacked layout and that pasted markup displays as text.
