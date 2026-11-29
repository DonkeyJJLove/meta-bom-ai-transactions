using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;

public static class Compare {
    public struct Terms {
        public long Amount, Expiry, Fee, MaxDebit;
        public string Beneficiary, Currency, Source, Target;
    }
    static bool Same(string a, string b) {return string.Equals(a,b,StringComparison.Ordinal);}

    // Bit order is the production BUSINESS_FIELDS order. All eight fields are evaluated.
    public static byte Differences(ref Terms original, ref Terms observed) {
        return (byte)((original.Amount != observed.Amount ? 1 : 0)
            | (Same(original.Beneficiary,observed.Beneficiary) ? 0 : 2)
            | (Same(original.Currency,observed.Currency) ? 0 : 4)
            | (original.Expiry != observed.Expiry ? 8 : 0)
            | (original.Fee != observed.Fee ? 16 : 0)
            | (original.MaxDebit != observed.MaxDebit ? 32 : 0)
            | (Same(original.Source,observed.Source) ? 0 : 64)
            | (Same(original.Target,observed.Target) ? 0 : 128));
    }
    public static void CompareTransfers(ref Terms mandate, ref Terms request, ref Terms writer, out byte union, out byte writerDiff) {
        writerDiff=Differences(ref mandate,ref writer);
        union=(byte)(Differences(ref mandate,ref request)|writerDiff);
    }
    public static void Expand(long index,int profile,long amount, out Terms mandate, out Terms request, out Terms writer) {
        string suffix=index.ToString(CultureInfo.InvariantCulture);
        long fee=(profile>=1 && profile<=3) ? 7:0;
        mandate=new Terms{Source="A",Target="B",Beneficiary="Case-"+suffix,Currency="PLN",Amount=amount,
                          Fee=fee,MaxDebit=amount+fee,Expiry=4102444800L};
        request=mandate;
        writer=mandate;
        switch(profile){
            case 4: writer.Source="C"; break;
            case 5: writer.Target="C"; break;
            case 6: writer.Beneficiary="Other-"+suffix; break;
            case 7: writer.Amount++; break;
            case 8: writer.Currency="EUR"; break;
            case 9: writer.Fee++; break;
            case 10: writer.MaxDebit++; break;
            case 11: writer.Expiry--; break;
            case 12: request.Target="C"; break;
        }
    }
    static string Hex(byte[] data){return BitConverter.ToString(data).Replace("-","").ToLowerInvariant();}
    static string Sum(byte[] data){using(var h=new SHA256Cng())return Hex(h.ComputeHash(data));}
    static string Decode(string s){return Encoding.UTF8.GetString(Convert.FromBase64String(s));}
    static Terms Parse(string[] a,int n){
        return new Terms{Amount=long.Parse(a[n]),Beneficiary=Decode(a[n+1]),Currency=Decode(a[n+2]),Expiry=long.Parse(a[n+3]),
                         Fee=long.Parse(a[n+4]),MaxDebit=long.Parse(a[n+5]),Source=Decode(a[n+6]),Target=Decode(a[n+7])};
    }
    static void Differential(string file){
        long rows=0;
        foreach(var line in File.ReadLines(file)){
            var a=line.Split('\t'); if(a.Length!=26)throw new InvalidDataException("invalid differential fixture");
            var m=Parse(a,0);var r=Parse(a,8);var w=Parse(a,16);byte u,v;
            CompareTransfers(ref m,ref r,ref w,out u,out v);
            if(u!=byte.Parse(a[24])||v!=byte.Parse(a[25]))throw new InvalidDataException("differential mismatch "+rows);
            rows++;
        }
        Console.WriteLine("matched "+rows);
    }
    const long Floor=12L*1024*1024*1024;
    static void Space(string dir){if(new DriveInfo(Path.GetPathRoot(dir)).AvailableFreeSpace<Floor+21000000)throw new IOException("disk_floor");}
    static string Part(string src, string dir, string expectedHash,int part){
        Space(dir);
        const int Length=10000000;
        byte[] input=new byte[13*32768],output=new byte[2*32768];
        long first=(long)part*Length, changes=0, writers=0;
        string name=part.ToString("D3"), dst=Path.Combine(dir,name+".deflate");
        if(File.Exists(dst)) throw new IOException("refusing an existing output");
        long[] counts=new long[16];
        string hin,hout;
        using(var readsha = new SHA256Cng())
        using(var writesha = new SHA256Cng())
        using(var file=new FileStream(Path.Combine(src,name+".bin"),FileMode.Open,FileAccess.Read,FileShare.Read,1048576,FileOptions.SequentialScan))
        using(var outFile=new FileStream(dst+".tmp",FileMode.CreateNew,FileAccess.Write,FileShare.None))
        using(var def=new DeflateStream(outFile,CompressionLevel.Optimal))
        {
            if(file.Length!=Length*13L)throw new InvalidDataException("wrong file length");
            for(int done=0;done<Length;){
                int n=Math.Min(32768,Length-done);
                for(int have=0;have<13*n;){int k=file.Read(input,have,13*n-have);if(k==0)throw new EndOfStreamException();have+=k;}
                readsha.TransformBlock(input,0,13*n,null,0);
                for(int j=0;j<n;j++){
                    int offset=j*13, profile=input[offset+8],amount=BitConverter.ToInt32(input,offset+9);
                    long id=BitConverter.ToInt64(input,offset),idx=first+done+j;
                    if(id!=idx||profile!=(idx&15)||amount!=1+(idx*2654435761L+6751379L)%1000000)throw new InvalidDataException("invalid input "+idx);
                    Terms m,r,w;byte u,v;Expand(id,profile,amount,out m,out r,out w);
                    CompareTransfers(ref m,ref r,ref w,out u,out v);
                    output[2*j]=u;output[2*j+1]=v;changes+=u==0?0:1;writers+=v==0?0:1;counts[profile]++;
                }
                writesha.TransformBlock(output,0,2*n,null,0);def.Write(output,0,2*n);done+=n;
            }
            readsha.TransformFinalBlock(new byte[0],0,0);writesha.TransformFinalBlock(new byte[0],0,0);
            hin=Hex(readsha.Hash);hout=Hex(writesha.Hash);
        }
        if(hin!=expectedHash)throw new InvalidDataException("input sha mismatch");
        File.Move(dst+".tmp",dst);
        string entry=string.Join("\t",new[]{name,hin,hout,new FileInfo(dst).Length.ToString(),changes.ToString(),writers.ToString(),
                                         string.Join(",",counts),DateTime.UtcNow.ToString("o")});
        Console.WriteLine(entry);return entry;
    }
    public static int Main(string[] args){
        if(args.Length==2 && args[0]=="diff"){Differential(args[1]);return 0;}
        if(args.Length!=3 || args[0]!="run" || !BitConverter.IsLittleEndian)return 2;
        var src=Path.GetFullPath(args[1]);var root=Path.GetFullPath(args[2]);
        if(Directory.Exists(root))throw new IOException("output already exists");
        var mana=File.ReadAllBytes(Path.Combine(Directory.GetParent(src).FullName,"SHA256SUMS.txt"));
        if(Sum(mana)!="9252003c7d694e35e1efd454fac116d7aec879945ac01d6031bf2d664979d24f")throw new InvalidDataException("source manifest pin");
        var hashes=Encoding.UTF8.GetString(mana).TrimEnd('\n').Split('\n');
        if(hashes.Length!=200)throw new InvalidDataException("manifest cardinality");
        Directory.CreateDirectory(root);
        using(var guard=new FileStream(Path.Combine(root,"active.lock"),FileMode.CreateNew,FileAccess.Write,FileShare.None)){
            var proc=Process.GetCurrentProcess();proc.PriorityClass=ProcessPriorityClass.BelowNormal;
            var ts=Stopwatch.StartNew();Console.WriteLine("start "+DateTime.UtcNow.ToString("o")+" host "+Environment.MachineName+" threads 2");
            var result=new string[200];
            Parallel.For(0,200,new ParallelOptions{MaxDegreeOfParallelism=2},p=>{
                string[] pair=hashes[p].Split(new[]{"  "},StringSplitOptions.None);
                if(pair.Length!=2||pair[1]!=p.ToString("D3")+".bin")throw new InvalidDataException("bad manifest name");
                result[p]=Part(src,root,pair[0],p);
            });
            File.WriteAllLines(Path.Combine(root,"masks.tsv"),result,new UTF8Encoding(false));
            Console.WriteLine("end "+DateTime.UtcNow.ToString("o")+" seconds "+ts.Elapsed.TotalSeconds.ToString("F3",CultureInfo.InvariantCulture)
                +" cpu_seconds "+proc.TotalProcessorTime.TotalSeconds.ToString("F3",CultureInfo.InvariantCulture));
        }
        return 0;
    }
}
