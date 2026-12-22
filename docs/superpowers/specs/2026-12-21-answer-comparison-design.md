# WorkSafeBC answer comparison

The first stakeholder session will use WorkSafeBC’s product-approved public AI search as the reference for an exploratory review of GraphRAG Zero. Stakeholders should be able to see whether both answers would give a reader the same understanding and next steps.

## Review flow

1. Submit a question in a fresh WorkSafeBC public search conversation in regular Chrome and wait for the answer.
2. Click the local Chrome extension to open a comparison tab with the captured question, answer, and source links. Choose a retrieval mode and generate the GraphRAG Zero answer for the captured question.
3. Read the original question, both full answers, and each answer’s source links together. Use two columns on wide screens and stack the panels on narrow screens. Label each panel with its system name.
4. Select one rating and optionally add a sentence explaining the difference. Start with a handful of familiar questions, then let stakeholders try their own. Use the materially different pairs to guide the discussion.

| Rating | Meaning |
| --- | --- |
| Close | Both answers give the same practical guidance. Wording, structure, and citation selection may differ. |
| Mostly close | The main guidance agrees, with a missing detail or difference worth noting. |
| Materially different | A difference in a requirement, exception, deadline, or next step could change what the reader does. Also applies when one tool answers and the other reports insufficient evidence or declines to answer the question. |

## App behavior

Use the existing search and answer endpoints for GraphRAG Zero and display its answer, coverage status, and source links. Keep the captured question, public answer, links, rating, and note in the comparison tab. For this pilot, reviewers can record examples they want to keep in their session notes.

Render captured answers as text and make valid HTTP or HTTPS source URLs clickable. Allow the source list to be empty. Show a failure or disabled status when GraphRAG Zero cannot run and preserve the captured public answer during retries. Show a capture error if the public site fails to return a completed reply. Distinguish technical failures from an answer that explicitly reports insufficient evidence.

Each capture opens a fresh comparison. Generating a new GraphRAG Zero answer clears the previous rating and note so they remain tied to the answer pair actually reviewed.

## Acceptance checks

- Capture a public answer with links and generate the GraphRAG Zero answer. Verify that both panels show the full text and their respective sources.
- Confirm that all three ratings and the optional note work, including a comparison where one answer reports insufficient evidence.
- Confirm that errors and unavailable results are visible, a retry preserves the public answer, and a new capture opens a fresh review.
- Check that both answers remain readable in the stacked layout and that captured content displays as text.
