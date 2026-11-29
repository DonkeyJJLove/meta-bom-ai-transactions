using System;
using System.IO;
using System.Text;
using System.Security.Cryptography;
using System.Diagnostics;
using System.Globalization;

public static class Verify {
    // Read every record back from committed data. Expected fields are evaluated
    // directly from the ordinal, independently of the generator's recurrence.
    public static int Main(string[] args) {
        if(args.Length != 1) return 2;
        string dir=Path.GetFullPath(args[0]);
        long index=0, bytesRead=0, amountSum=0;
        long[] profiles=new long[16]; var timer=Stopwatch.StartNew();
        var manifest=new StringBuilder();
        Console.WriteLine("START "+DateTime.UtcNow.ToString("o"));
        if(!BitConverter.IsLittleEndian) throw new NotSupportedException();
        for(int p=0;p<200;p++) {
            string name=p.ToString("D3",CultureInfo.InvariantCulture)+".bin";
            string path=Path.Combine(dir,name);
            string hash;
            using(var sha=new SHA256Cng())
            using(var input=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read,1024*1024,FileOptions.SequentialScan)) {
                if(input.Length!=130000000L) throw new InvalidDataException("Incorrect part length: "+name);
                byte[] buf=new byte[13*32768];
                for(int rec=0;rec<10000000;) {
                    int n=Math.Min(32768,10000000-rec), length=13*n;
                    for(int used=0;used<length;) {
                        int count=input.Read(buf,used,length-used);
                        if(count==0) throw new EndOfStreamException();
                        used+=count;
                    }
                    sha.TransformBlock(buf,0,length,null,0);
                    for(int j=0;j<length;j+=13,rec++,index++) {
                        long id=BitConverter.ToInt64(buf,j);
                        int profile=buf[j+8], money=BitConverter.ToInt32(buf,j+9);
                        if(id!=index || profile!=index%16 || money!=((index*2654435761L+6751379)%1000000)+1)
                            throw new InvalidDataException("Input differs at "+index);
                        profiles[profile]++; amountSum+=money;
                    }
                    bytesRead+=length;
                }
                sha.TransformFinalBlock(new byte[0],0,0);
                hash=BitConverter.ToString(sha.Hash).Replace("-","").ToLowerInvariant();
            }
            string line=hash+"  "+name+"\n";
            if(File.ReadAllText(Path.ChangeExtension(path,"sha256"))!=line) throw new InvalidDataException("SHA256 mismatch for "+name);
            manifest.Append(line);
            Console.WriteLine("part "+p+" verified at "+DateTime.UtcNow.ToString("o"));
        }
        if(index!=2000000000L || bytesRead!=26000000000L || amountSum!=1000001000000000L) throw new InvalidDataException("Final totals mismatch");
        foreach(long count in profiles) if(count!=125000000L) throw new InvalidDataException("Profile cardinality");
        string outdir=Directory.GetParent(dir).FullName;
        File.WriteAllText(Path.Combine(outdir,"SHA256SUMS.txt"),manifest.ToString(),new UTF8Encoding(false));
        Console.WriteLine("END "+DateTime.UtcNow.ToString("o")+" duration_s "+timer.Elapsed.TotalSeconds.ToString("F3",CultureInfo.InvariantCulture));
        Console.WriteLine("verified_cases="+index+" bytes_read="+bytesRead+" amount_sum="+amountSum+" profiles="+String.Join(",",profiles));
        return 0;
    }
}
