# Java / Kotlin Toolchain Rules

Disclosed reference for [`AGENTS.md`](../../AGENTS.md) and [`.agents/rules/cross-repo-invariants.md`](../../.agents/rules/cross-repo-invariants.md). Load when editing Java or Kotlin projects (`java-language-server`, `retro-common`, `sfx-optimizer`, `retro-lsp`, `sfx-studio`).

1. **JDK Target**: All JVM projects target **Java 26** (`--release 26`). Use modern Java features (switch expressions, pattern matching, records, modules).
2. **Maven Wrapper**: Invoke `./mvnw` from the subproject directory (or `./tools/build-all.sh`) rather than system `mvn`.
3. **Local Artifact Synchronization**: After modifying upstream libraries (`java-language-server`, `retro-common`, or `sfx-optimizer`), install to `~/.m2` so downstream consumers pick up API changes:
   ```bash
   ./mvnw clean install -DskipGpg=true
   # or from workspace root:
   ./tools/install-local.sh
   ```
4. **Formatting (Spotless)**: Run `./mvnw spotless:apply` after modifying Java or Kotlin code (Google Java Format for Java, KtLint for Kotlin). Verify with `./mvnw spotless:check` before committing.
5. **Javadoc Validation**: Modified JVM subprojects must pass Javadoc generation with zero errors: `./mvnw compile javadoc:javadoc` (or `./mvnw clean verify -Dgpg.skip=true`). In modular projects like `retro-lsp`, run `compile`/`test` first so `dependency:copy-dependencies` populates `target/dependency` for JPMS `--module-path`.
6. **Kotlin Loop Guard**: Avoid bare `return@repeat` issues caught by `tools/git-hooks/pre-commit`.
