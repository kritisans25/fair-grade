export const SUPPORTED_LANGUAGES = ['python', 'cpp', 'java'] as const

export const LANGUAGE_LABELS: Record<string, string> = {
  python: 'Python',
  cpp: 'C++17',
  java: 'Java 17',
}

export const CPP_STARTER = `#include <iostream>
#include <vector>

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);

    // Read from stdin and write your answer to stdout.

    return 0;
}
`

export const JAVA_STARTER = `import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.util.StringTokenizer;

public class Main {
    public static void main(String[] args) throws IOException {
        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));

        // Read from stdin and write your answer to stdout.
    }
}
`

export function starterForLanguage(language: string, pythonStarter: string): string {
  if (language === 'cpp') return CPP_STARTER
  if (language === 'java') return JAVA_STARTER
  return pythonStarter
}

export function isAnyStarter(code: string, pythonStarter: string): boolean {
  const trimmed = code.trim()
  return (
    trimmed === '' ||
    trimmed === pythonStarter.trim() ||
    trimmed === CPP_STARTER.trim() ||
    trimmed === JAVA_STARTER.trim()
  )
}
