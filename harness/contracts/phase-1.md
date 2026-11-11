# Phase 1: Simpler UI

Goal: Make the app calmer and faster to use: four destinations, one chat, one next step on Home, no decorative motion, and a loading state on every route.

## Done when (all machine-checked unless marked manual)
1. Spinning cube component removed
2. Animated landscape component removed
3. Progress stepper component exists
4. Primary navigation has four items
5. Sidebar promo card removed
6. Chat button no longer wiggles
7. Every route has a loading skeleton
8. One global reduced-motion rule
9. Decorative cube keyframes deleted
10. TypeScript compiles
11. ESLint passes
12. Production build succeeds
13. Accessibility test exists
14. `python3 harness/phase.py check 1` reports every required condition green, and the code gate passes.

## Evals that must pass
- Playwright smoke tests (app running on port 3001, E2E_EMAIL and E2E_PASSWORD set): passed >=1
- Accessibility scan (axe) finds no serious violations: passed >=1
- Home page speed on a mid-range phone (Lighthouse; you record it): home_lcp_seconds <=2.5, home_inp_ms <=200

## Pass 1 scope
- Remove the spinning cube and the animated landscape; add a five-stage progress stepper (grade, quiz, goal, plan, college) in their place
- Home: one Next Step card, the stepper, an Updates drawer (reusing the existing agent activity data) and one 'pick up where you left off' row; drop the hero confetti and the duplicate profile and path cards
- Navigation: Home, Explore, My Path, Profile; Settings, Help and the staff dashboard move to an account menu; five tabs on phones
- One chat: remove the pop-up bubble, the wiggle animation and the sidebar promo card; the docked panel and /counselor show the same thread
- Profile tabs: About me, Grades and tests, Documents, Interest quiz, What your counselor remembers; the old routes redirect
- A loading.tsx skeleton for every route, Suspense around slow cards, useTransition for saves, static rendering for career pages where safe
- One global prefers-reduced-motion rule; delete the unused decorative keyframes
- An axe accessibility test in Playwright for Home, Explore, My Path and Profile

## Out of scope
- Page-by-page visual polish
- Copy rewrite
- Backend changes (the Updates drawer uses the existing activity endpoint)

## Left for the person (deep dive)
- Visual design pass: spacing, type, color tokens, dark mode
- Break up the largest screens (My Path workspace, Interest quiz, Counselor workspace)
- Empty, error and offline states for each screen
- Copy review with real students
- Performance budgets from a Lighthouse baseline
- Visuals for the confirm card and step chips (built in phase 4)
