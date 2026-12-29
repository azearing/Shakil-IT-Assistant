using System.Diagnostics;

namespace ShakilITAssistant.Desktop;

public enum RepairAction
{
    FlushLocalDnsCache
}

public sealed record RepairProposal(RepairAction Action, string Reason, bool RequiresUserApproval = true);

public sealed class SafeRepairExecutor
{
    // This allowlist is intentionally small. Never accept executable paths or shell text from an AI response.
    public IReadOnlyList<RepairProposal> ValidateAiPlan(IEnumerable<string> proposedActionIds, string reason)
    {
        var proposals = new List<RepairProposal>();
        foreach (var id in proposedActionIds.Distinct(StringComparer.OrdinalIgnoreCase))
        {
            if (string.Equals(id, "flush_local_dns_cache", StringComparison.OrdinalIgnoreCase))
                proposals.Add(new RepairProposal(RepairAction.FlushLocalDnsCache, reason));
            else
                throw new InvalidOperationException($"Repair action '{id}' is not allowlisted. No action was executed.");
        }
        return proposals;
    }

    public async Task<string> ExecuteAsync(RepairProposal proposal, bool userApproved, CancellationToken token = default)
    {
        if (!userApproved)
            throw new UnauthorizedAccessException("User approval is required. No repair was executed.");

        return proposal.Action switch
        {
            RepairAction.FlushLocalDnsCache => await FlushDnsAsync(token),
            _ => throw new InvalidOperationException("Repair action is not supported.")
        };
    }

    private static async Task<string> FlushDnsAsync(CancellationToken token)
    {
        using var process = new Process
        {
            StartInfo = new ProcessStartInfo
            {
                FileName = "ipconfig.exe",
                Arguments = "/flushdns",
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            }
        };
        if (!process.Start()) throw new InvalidOperationException("Could not start ipconfig.");
        var outputTask = process.StandardOutput.ReadToEndAsync(token);
        var errorTask = process.StandardError.ReadToEndAsync(token);
        await process.WaitForExitAsync(token);
        var output = await outputTask;
        var error = await errorTask;
        if (process.ExitCode != 0)
            throw new InvalidOperationException($"DNS cache flush failed: {error}");
        return string.IsNullOrWhiteSpace(output) ? "DNS cache flush completed." : output.Trim();
    }
}
