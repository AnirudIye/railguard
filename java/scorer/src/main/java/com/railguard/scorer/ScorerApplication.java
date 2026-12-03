package com.railguard.scorer;

import com.railguard.scorer.cli.Cli;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class ScorerApplication {

  public static void main(String[] args) {
    if (args.length > 0 && Cli.COMMANDS.contains(args[0])) {
      System.exit(Cli.run(args)); // parity and bench run without the web server (spec 9.8)
    }
    SpringApplication.run(ScorerApplication.class, args);
  }
}
