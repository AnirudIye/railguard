// Plugins and dependencies come from Maven Central only (spec 2.7).
pluginManagement { repositories { mavenCentral() } }

dependencyResolutionManagement {
  repositoriesMode = RepositoriesMode.FAIL_ON_PROJECT_REPOS
  repositories { mavenCentral() }
}

rootProject.name = "railguard"

include("scorer")
