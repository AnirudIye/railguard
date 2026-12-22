plugins {
  java
  jacoco
  alias(libs.plugins.spring.boot)
  alias(libs.plugins.spotless)
}

java { toolchain { languageVersion = JavaLanguageVersion.of(21) } }

dependencies {
  implementation(platform(libs.spring.boot.bom))
  implementation(libs.spring.boot.starter.webmvc)
  implementation(libs.spring.boot.starter.actuator)
  implementation(libs.jackson.dataformat.yaml)
  implementation(libs.kafka.streams)
  implementation(libs.onnxruntime)
  runtimeOnly(libs.micrometer.registry.prometheus)
  testImplementation(libs.micrometer.registry.prometheus) // tests read the histogram buckets

  testImplementation(platform(libs.spring.boot.bom))
  testImplementation(libs.spring.boot.starter.test)
  testImplementation(libs.json.schema.validator)
  testImplementation(libs.kafka.streams.test.utils)
  testImplementation(libs.testcontainers.kafka)
  testImplementation(libs.testcontainers.junit.jupiter)
  testImplementation(libs.awaitility)
  testRuntimeOnly(libs.junit.platform.launcher)

  annotationProcessor(libs.errorprone.core)
  testAnnotationProcessor(libs.errorprone.core)
}

// Error Prone wired by hand, following errorprone.info/docs/installation: its Gradle plugin is
// published only to the Gradle Plugin Portal, and this build uses Maven Central only.
tasks.withType<JavaCompile>().configureEach {
  options.isFork = true
  options.forkOptions.jvmArgs =
    listOf("api", "file", "main", "model", "parser", "processing", "tree", "util").map {
      "--add-exports=jdk.compiler/com.sun.tools.javac.$it=ALL-UNNAMED"
    } + listOf("code", "comp").map { "--add-opens=jdk.compiler/com.sun.tools.javac.$it=ALL-UNNAMED" }
  options.compilerArgs.addAll(
    listOf(
      "-XDcompilePolicy=simple",
      "--should-stop=ifError=FLOW",
      "-XDaddTypeAnnotationsToSymbol=true", // needed on JDK 21, google/error-prone#5426
      "-Xplugin:ErrorProne",
      "-Werror",
    )
  )
}

spotless { java { googleJavaFormat(libs.versions.google.java.format.get()) } }

// contracts/ is the only copy of the schemas, samples, rules and XSD (spec 5.2); ship it in the jar.
tasks.processResources { from("../../contracts") { into("contracts") } }

tasks.bootJar { archiveFileName = "scorer.jar" }

// The tests' tiny model, built by Python each time its inputs change: ONNX files stay out of git.
val testModel by
  tasks.registering(Exec::class) {
    description = "Builds the deterministic test model (scripts/make-test-model.py)."
    val repo = rootProject.projectDir.parentFile
    val out = layout.buildDirectory.dir("test-model").get().asFile
    val fixture = file("src/test/resources/fixtures/parity-small")
    workingDir = repo
    commandLine(
      "uv", "run", "python", "scripts/make-test-model.py", "--out", out.path, "--fixture", fixture.path,
    )
    inputs.file(repo.resolve("scripts/make-test-model.py"))
    inputs.files(fileTree(repo.resolve("py/rg_train/src")) { include("**/*.py") })
    inputs.dir(repo.resolve("contracts/features"))
    inputs.dir(fixture)
    outputs.dir(out)
  }

tasks.test {
  dependsOn(testModel)
  useJUnitPlatform { excludeTags("parity-50k") }
  // Colima (the dev laptop) needs these for Testcontainers; Docker Desktop and CI don't.
  val colimaSocket = file("${System.getProperty("user.home")}/.colima/default/docker.sock")
  if (colimaSocket.exists() && System.getenv("DOCKER_HOST") == null) {
    environment("DOCKER_HOST", "unix://$colimaSocket")
    environment("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", "/var/run/docker.sock")
  }
  jvmArgs("-Xshare:off") // Mockito's agent appends to the boot classpath; avoids the CDS warning
  finalizedBy(tasks.jacocoTestReport)
}

tasks.jacocoTestReport { reports { xml.required = true } } // java.yml prints line coverage from it

// make parity: the 50,000-payment slice against the reference (M4 plan D3).
val parityTest by
  tasks.registering(Test::class) {
    description = "Online features against the reference on the exported 50,000-payment slice."
    group = "verification"
    testClassesDirs = sourceSets.test.get().output.classesDirs
    classpath = sourceSets.test.get().runtimeClasspath
    useJUnitPlatform { includeTags("parity-50k") }
    systemProperty(
      "parity.fixture",
      providers.gradleProperty("parity.fixture").getOrElse("build/fixtures/slice-50k"),
    )
    maxHeapSize = "2g"
    testLogging { showStandardStreams = true }
  }
