# S1: main starts clean with the accepted vision, roadmap, stack and decisions

Epic: RigTheme 1.0.0, E0: baseline and adoption

## Capability

main starts clean with the accepted vision, roadmap, stack and decisions

## Acceptance criteria

### S1-AC-001

main holds vision.md, roadmap.md, stack.md, decisions.md and README.md with exactly the accepted text.

- Reference: SHA-256 of each committed file: vision.md 9ef9a89111883fdfb338cca24a6ec83943ffd490ede865f1041993d2c674fc49; roadmap.md 57d1f76395ed43c48a4f8e32a064e317cf9eeb8fbd9c1abb97bb0d5664b2a725; stack.md cfeec28b88e0300ae89e5dab00d6e54e2dfe0a24c3f5d03aa515cf2041b2d110; decisions.md 1e36405fee619a4fa4ee615535b5c96b995e5e2925c9b9354fd6bf8c166cbc39; README.md e6ed6bfccaeec36ebcd37d6190f1cb8e4eb606c048f46f24b0be72b5a762b0a5.
- Cites: answer Q-01; answer Q-04; answer Q-05; answer Q-06; answer Q-07; answer Q-08; brief brief.md, ## 3. The owner's rules the rebuild must keep

### S1-AC-002

main tracks nothing else, apart from specs/. The 0.2.0 program is gone from main and stays in its history.

- Reference: git ls-files outside specs/ lists README.md, decisions.md, roadmap.md, stack.md, vision.md.
- Cites: brief brief.md, ## 6. How it runs in the factory; answer Q-01

### S1-AC-003

The branch baseline-0.3.2, both update tags and both GitHub Releases are untouched, so PCs find the same update as before.

- Reference: Provisional: git ls-remote before and after the merge prints the same line for refs/heads/baseline-0.3.2 (eb7f41a6cbb0e6bf84735162b120e36c3645bf66, or a later copy that has it as an ancestor) and for every tag, and gh release list prints the same releases.
- Cites: answer Q-03; answer Q-04

## Decisions

### D-01: Where does the 0.3.2 code live during the rebuild?

- Chosen: On the branch baseline-0.3.2, read at a pinned commit; main starts clean.
- Not taken: A legacy/ folder on main, as the brief drafted (The kit's lint, type and dependency checks cover the whole tree and allow no exceptions, so its install would stay red until the old code was rewritten.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ## 6. How it runs in the factory; philosophy factory.md, F-GATE-02

## Owner's answers cited

- Q-01: What is the work? Answer: take a look at the gaming pc custom lighting session, and from, it gather all the information regarding rigtheme. let a fable medium agent analyze the code, the conversation, and then design the app to be rebuilt via the factory, adhering to all of its principles. do not make a diagram until i tell you to. RigTheme has a public github repo and should stay there. the goal is to rebuild it as a scalable and maintainable peice of software and graduate it to version 1.0.0
- Q-04: How do updates reach a PC? Answer: i dont send anyone updates. users check for updates and if a new one exists, have the option of updating. that is how the update software should work. if it doesnt today, it needs a rebuild
- Q-05: What is in 1.0.0? Answer: i only use the main rigtheme app. the shared library goes out with the versions. its part of the software
- Q-06: Does 1.0.0 have an installer? Answer: an installer should be part of v1 yes. until then just dont show the install link
- Q-07: What must a first install do? Answer: main thing i want is for rigtheme to work when first installed, regardless of what else may be installed on the host machine. if rigtheme knows of software issues, it should raise them as a popup to the user. it should also, on first install, walk a user through setup of all rgb/screen components installed on his system. that can be done via video or as a step by step questionnaire
- Q-08: What about DDR5 memory lights? Answer: lets just keep ddr5 rgb lights off the menu
- Q-03: Who pushes the baseline, and what happens to 0.3.x work meanwhile? Answer: as far as rigtheme redesign, take a stable version and push to github, the local lighting session can continue its work in parallel
