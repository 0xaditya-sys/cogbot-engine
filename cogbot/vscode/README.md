# Cogbot for VS Code

Install the Cogbot CLI 0.17 or newer and run cogbot setup. Open a trusted local repository at its root. Right-click a file in the editor or search for Cogbot in the command palette. Select text to limit the explicit snippet, or leave the selection empty for nearby file context. The agent can also retrieve related files from the project. Your configured model receives these inputs.

Choose Suggest Inline and press Tab to accept the suggestion. Explain Diagnostic shows a brief inline note and the full answer in the Cogbot output panel. Propose Workspace Edits previews each file in a diff and asks before writing the batch. Save dirty target files and repeat the request if the proposal is blocked. Use the CLI /undo command for applied checkpoints. The extension sends no automatic requests while typing.

The optional cogbot.executable setting selects a native CLI binary or executable script. The default Windows configuration uses the managed cogbot.cmd launcher. Restart VS Code after installing the CLI.
