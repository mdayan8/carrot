# Security

Report vulnerabilities through GitHub's private "Report a vulnerability" button on the Security tab. Please do not open public issues for them. We aim to reply within 72 hours.

What Carrot sends where: the changed lines of a pull request go to the model provider you configure, using your key, and nowhere else. Run it against a local model (`provider: ollama`) and nothing leaves your network. Carrot never stores code or keys.

Pull request content is treated as untrusted input. Carrot's prompt tells the model to ignore instructions found in diffs, and Carrot only posts findings that point at lines the diff actually adds.
