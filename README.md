<picture><source media="(prefers-color-scheme: dark)" srcset="assets/hero-dark.svg"><img src="assets/hero-light.svg" width="100%" alt="hex1n - Backend Engineer (Java) - Java, Spring, Go, MCP, Claude Code, Codex"></picture>

Building agent tooling for real engineering work: skills, MCP servers and verification plugins that Claude Code and Codex use in Java backend projects.

## Agent skills and workflow

**[organon](https://github.com/hex1n/organon)** · JavaScript<br>
Core skills that help coding agents investigate, design, implement and review changes.

**[java-engineering-skills](https://github.com/hex1n/java-engineering-skills)** · Claude Code / Codex plugin<br>
Version-aware Java 8–21 backend skills: language use, module design, concurrency, Spring Boot, MySQL, testing and JVM performance.

**[stepwitness](https://github.com/hex1n/stepwitness)** · Claude Code / Codex plugin<br>
End-to-end business verification. It checks a flow from the page or the API and leaves a report with evidence and rerun steps.

```sh
claude plugin marketplace add https://github.com/hex1n/stepwitness.git --scope user
claude plugin install stepwitness@stepwitness --scope user
```

## MCP servers

**[db-mcp](https://github.com/hex1n/db-mcp)** · Go<br>
One binary for inspecting test databases (MySQL, OceanBase, Redis) from Codex and Claude Code.

```sh
go install github.com/hex1n/db-mcp/cmd/db-mcp@latest
```

**[sofarpc-cli](https://github.com/hex1n/sofarpc-cli)** · Go<br>
Agent-first local MCP server for SOFARPC generic invoke, in pure Go.

```sh
go install github.com/hex1n/sofarpc-cli/cmd/sofarpc-mcp@latest
```
