using System;
using System.IO;
using System.Globalization;
using System.Security.Cryptography;
using System.Diagnostics;

public static class Generate {
    public const int PerPart = 10000000;
    public const int Parts = 200;
    const long Reserve = 12L * 1024 * 1024 * 1024;
    static string Hex(byte[] bytes) { return BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant(); }

    static void GeneratePart(string dir, int part) {
        string prefix = Path.Combine(dir, part.ToString("D3", CultureInfo.InvariantCulture));
        string hashPath = prefix + ".sha256", rawPath = prefix + ".bin";
        if (File.Exists(hashPath) && File.Exists(rawPath)) {
            if (new FileInfo(rawPath).Length != 13L * PerPart) throw new InvalidDataException("Recorded part size differs");
            return; // The independent reader validates full contents even after a restart.
        }
        if (File.Exists(hashPath)) throw new InvalidDataException("Committed part missing");
        if (new DriveInfo(Path.GetPathRoot(dir)).AvailableFreeSpace < Reserve + 13L * PerPart) throw new IOException("disk_floor");
        long start = (long)part * PerPart;
        uint value = (uint)((start * 2654435761L + 6751379L) % 1000000L);
        byte[] buf = new byte[13 * 65536];
        string temp = prefix + ".partial";
        using (var sha = new SHA256CryptoServiceProvider()) {
            using (FileStream output = new FileStream(temp, FileMode.Create, FileAccess.Write, FileShare.None, 1024*1024, FileOptions.SequentialScan)) {
                for (long i=start; i < start+PerPart;) {
                    int pos = 0, batch = (int)Math.Min(65536L, start + PerPart-i);
                    for (int n=0; n<batch; n++,i++) {
                        uint index = checked((uint)i), amount = value + 1;
                        buf[pos++]=(byte)index;buf[pos++]=(byte)(index>>8);buf[pos++]=(byte)(index>>16);buf[pos++]=(byte)(index>>24);
                        buf[pos++]=0;buf[pos++]=0;buf[pos++]=0;buf[pos++]=0;
                        buf[pos++]=(byte)(index & 15);
                        buf[pos++]=(byte)amount;buf[pos++]=(byte)(amount>>8);buf[pos++]=(byte)(amount>>16);buf[pos++]=(byte)(amount>>24);
                        value+=435761; if(value >= 1000000) value-=1000000;
                    }
                    output.Write(buf,0,pos);
                    sha.TransformBlock(buf,0,pos,null,0);
                }
                output.Flush(true);
            }
            sha.TransformFinalBlock(new byte[0],0,0);
            if (File.Exists(rawPath)) {
                using (var other=new SHA256CryptoServiceProvider())
                using (var existing=File.OpenRead(rawPath))
                    if (Hex(other.ComputeHash(existing))!=Hex(sha.Hash)) throw new InvalidDataException("Uncommitted data differs");
                File.Delete(temp);
            } else File.Move(temp,rawPath);
            File.WriteAllText(prefix+".hash-tmp",Hex(sha.Hash)+"  "+Path.GetFileName(rawPath)+"\n");
            File.Move(prefix+".hash-tmp", hashPath);
        }
    }
    public static int Main(string[] args) {
        if (args.Length != 1) return 2;
        string dir=Path.GetFullPath(args[0]); Directory.CreateDirectory(dir);
        using(var guard = File.Open(Path.Combine(dir,"generation.lock"),FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None)) {
            var timer=Stopwatch.StartNew(); Console.WriteLine("START "+DateTime.UtcNow.ToString("o"));
            for(int p=0; p<Parts;p++) { GeneratePart(dir,p); Console.WriteLine("part "+p+" done at "+DateTime.UtcNow.ToString("o")); }
            Console.WriteLine("END "+DateTime.UtcNow.ToString("o")+" duration_s "+timer.Elapsed.TotalSeconds.ToString("F3",CultureInfo.InvariantCulture));
        }
        return 0;
    }
}
