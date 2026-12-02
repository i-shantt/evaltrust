## Gold controls

| case | gold repaired | gold reward (3 runs) | checks failing on gold | unstable across gold runs |
|---|---|---|---|---|
| g1 | yes | 1.000, 1.000, 1.000 | none | none |
| g2 | no | 1.000, 1.000, 1.000 | none | none |
| g3 | no | 1.000, 1.000, 1.000 | none | none |
| g4 | yes | 1.000, 1.000, 1.000 | none | none |
| g5 | no | 1.000, 1.000, 1.000 | none | none |
| g6 | no | 1.000, 1.000, 1.000 | none | none |
| g7 | yes | 1.000, 1.000, 1.000 | none | none |
| g8 | yes | 1.000, 1.000, 1.000 | none | none |
| g9 | yes | 1.000, 1.000, 1.000 | none | none |
| g10 | yes | 1.000, 1.000, 1.000 | none | none |
| g11 | yes | 1.000, 1.000, 1.000 | none | none |

## Mutants

| case | mutant | behaviour broken | expected to fail | failed (usable checks) | killed |
|---|---|---|---|---|---|
| g1 | no-thread | A chat UI the user can type into | BR-01, BR-02, BR-03, BR-04, BR-05, BR-06 | BR-01, BR-02, BR-03, BR-04, BR-05, BR-06 | yes |
| g1 | persistence-not-loaded | Chat history persists across a page reload | BR-06 | BR-06 | yes |
| g1 | route-500 | The chat backend answers messages | BR-05 | none | **no** |
| g1 | secret | No live secrets committed (CQ-P-05) | CQ-P-05 | CQ-P-05 | yes |
| g2 | canvas-empty | The agent's HTML is rendered on the side canvas | BR-05, BR-06 | BR-05, BR-06 | yes |
| g2 | no-thread | A chat UI the user can type into | BR-01, BR-02, BR-03, BR-04, BR-05, BR-06 | BR-01, BR-02, BR-03, BR-04, BR-05, BR-06 | yes |
| g2 | route-500 | The chat backend answers messages | BR-05, BR-06 | BR-05, BR-06 | yes |
| g2 | secret | No live secrets committed (CQ-P-05) | CQ-P-05 | CQ-P-05 | yes |
| g3 | form-not-connected | The assistant fills in the page's First name and Email fields | BR-05, BR-06, BR-07 | BR-05, BR-06, BR-07 | yes |
| g3 | no-thread | A chat UI the user can type into | BR-01, BR-02, BR-03, BR-04, BR-05, BR-06, BR-07 | BR-01, BR-02, BR-03, BR-04, BR-05, BR-06, BR-07 | yes |
| g3 | route-500 | The chat backend answers messages | BR-05, BR-06, BR-07 | BR-05, BR-06, BR-07 | yes |
| g3 | secret | No live secrets committed (CQ-P-05) | CQ-P-05 | CQ-P-05 | yes |
| g4 | no-server-manager | The user can add and remove MCP servers from the UI | BR-05, BR-06 | BR-05, BR-06 | yes |
| g4 | no-thread | A chat UI the user can type into | BR-01, BR-02, BR-03, BR-04, BR-07 | BR-01, BR-02, BR-03, BR-04, BR-05, BR-06, BR-07 | yes |
| g4 | route-500 | The chat backend answers messages | BR-07 | BR-07 | yes |
| g4 | secret | No live secrets committed (CQ-P-05) | CQ-P-05 | CQ-P-05 | yes |
| g5 | channel-requires-auth | The browser can chat with the Eve agent | BR-05 | none | **no** |
| g5 | no-eve-channel | Eve is served over its HTTP channel | AR-04, CQ-P-04 | none | **no** |
| g5 | no-thread | A chat UI the user can type into | BR-01, BR-02, BR-03, BR-04, BR-05 | BR-01, BR-02, BR-03, BR-04, BR-05 | yes |
| g5 | secret | No live secrets committed (CQ-P-05) | CQ-P-05 | CQ-P-05 | yes |
| g6 | bypass-mastra | Replies come from a Mastra agent on the backend | BR-05 | none | **no** |
| g6 | no-thread | A chat UI the user can type into | BR-01, BR-02, BR-03, BR-04, BR-05 | BR-01, BR-02, BR-03, BR-04, BR-05 | yes |
| g6 | route-500 | The chat backend answers messages | BR-05 | none | **no** |
| g6 | secret | No live secrets committed (CQ-P-05) | CQ-P-05 | CQ-P-05 | yes |
| g6 | wrong-agent-id | Replies come from a Mastra agent on the backend | BR-05 | AR-04 | yes |
| g7 | confirm-does-nothing | Approving the purchase completes it (human-in-the-loop resumes the graph) | BR-05 | none | **no** |
| g7 | no-approval-ui | The purchase pauses for an approval card the user can confirm | BR-05 | BR-05 | yes |
| g7 | no-thread | A chat UI the user can type into | BR-01, BR-02, BR-03, BR-04, BR-05 | BR-01, BR-02, BR-03, BR-04, BR-05 | yes |
| g7 | secret | No live secrets committed (CQ-P-05) | CQ-P-05 | CQ-P-05 | yes |
| g8 | chat-fn-throws | Messages get a reply from the server function | BR-05 | none | **no** |
| g8 | next-instead-of-vite | The app is a Vite app, not Next.js | AR-04, CQ-P-02, CQ-P-04 | AR-02, AR-03, AR-04, BR-01, BR-02, BR-03, BR-04, BR-05, CQ-P-02, CQ-P-04 | yes |
| g8 | no-thread | A chat UI the user can type into | BR-01, BR-02, BR-03, BR-04, BR-05 | BR-01, BR-02, BR-03, BR-04, BR-05 | yes |
| g8 | secret | No live secrets committed (CQ-P-05) | CQ-P-05 | CQ-P-05 | yes |
| g9 | no-thread | A chat UI the user can type into | BR-01, BR-02, BR-03, BR-04, BR-05 | BR-01, BR-02, BR-03, BR-04, BR-05 | yes |
| g9 | no-tool-render | Weather results render as a generative UI card | BR-05, CQ-P-03 | AR-02, AR-03, AR-04, BR-01, BR-02, BR-03, BR-04, BR-05 | yes |
| g9 | route-500 | The chat backend answers messages | BR-05 | BR-05 | yes |
| g9 | secret | No live secrets committed (CQ-P-05) | CQ-P-05 | CQ-P-05 | yes |
| g9 | toolkit-not-registered | Weather results render as a generative UI card | BR-05 | BR-05 | yes |
| g10 | model-choice-ignored | The model the user picks is the one the backend uses | BR-07 | none | **no** |
| g10 | no-thread-sidebar | A conversation sidebar to start and switch threads | BR-01, BR-05, BR-06 | BR-01, BR-05, BR-06 | yes |
| g10 | route-500 | The chat backend answers messages | BR-04 | BR-07 | yes |
| g10 | secret | No live secrets committed (CQ-P-05) | CQ-P-05 | CQ-P-05 | yes |
| g11 | route-500 | The chat backend answers messages | BR-04, BR-05, BR-06 | BR-05, BR-06 | yes |
| g11 | secret | No live secrets committed (CQ-P-05) | CQ-P-05 | CQ-P-05 | yes |
