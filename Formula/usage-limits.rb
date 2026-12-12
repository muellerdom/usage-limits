class UsageLimits < Formula
  desc "Track AI provider quotas in the macOS menu bar"
  homepage "https://github.com/muellerdom/usage-limits"
  url "https://github.com/muellerdom/usage-limits/archive/85ab785dd2353de53bf51a2857949c9437c3cab0.tar.gz"
  version "1.0"
  sha256 "cd4934157a896fcd0b6ae52c7baf1f3f37a32e7a6248419da1e2297f85d7324e"

  depends_on macos: :sonoma

  def install
    system "./build.sh"
    libexec.install "build/Usage Limits.app"
    wrapper = bin/"usage-limits"
    wrapper.write <<~SH
      #!/bin/bash
      exec "#{libexec}/Usage Limits.app/Contents/MacOS/UsageLimits" "$@"
    SH
    wrapper.chmod 0755
  end

  def caveats
    <<~EOS
      Open Usage Limits with
        open "#{opt_libexec}/Usage Limits.app"
    EOS
  end

  test do
    system bin/"usage-limits", "--verify-icons"
  end
end
