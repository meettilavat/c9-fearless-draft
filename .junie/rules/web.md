# The web app

A coach reads it in a hurry, and some readers have never played League. It looks like a coach's whiteboard.

- The first line of a page answers the question the page is for. The evidence comes below it.
- Use what is there: colors, type and spacing from `web/src/styles/base.css`, shared parts from `web/src/parts/`. Look
  there before you write a new one.
- Blue and red mean the two sides of a draft and nothing else. Yellow means "look here", for one thing at a time.
- No cards, gradients, glows, badges, decorative icons or all-caps labels.
- Text in the app: sentence case, plain verbs, short sentences, American spelling. Buttons say what they do.
- Everything works with the keyboard and a screen reader. Color is never the only sign of something.
- Nothing scrolls sideways at any width from 320 pixels up. Tablets count: a coach may hold one next to the stage. Plan,
  Scout and Practice also have to print well.
- Loading and errors go through `Fresh` in `web/src/parts/controls.tsx`, so old numbers never pass for new ones.
- `web/src/lib/api.ts` has the types of what the API returns. Change them together with `api.py`.
