using System;
using System.IO;
using System.Text;
using System.Diagnostics;
using System.Globalization;
using System.Security.Cryptography;

// Lossless procedural archive. A literal correction describes every byte
// that differs from the format's reference sequence.
public static class Archive {
    static readonly byte[] Magic = Encoding.ASCII.GetBytes("MBINPUT1");
    const long Total = 26000000000L;
    const int PartRows = 10000000;
    static string Hex(byte[] data) { return BitConverter.ToString(data).Replace("-","").ToLowerInvariant(); }
    static void Reference(byte[] b,int count,long start) {
        for(int j=0;j<count;j++,start++) {
            int k=j*13;
            for(int s=0;s<8;s++) b[k+s]=(byte)(start>>(8*s));
            b[k+8]=(byte)(start%16);
            int amount=1+(int)((start*2654435761L+6751379L)%1000000L);
            for(int s=0;s<4;s++) b[k+9+s]=(byte)(amount>>(8*s));
        }
    }
    static void ReadFully(Stream stream,byte[] b,int n) {
        int pos=0;
        while(pos<n) { int got=stream.Read(b,pos,n-pos); if(got==0) throw new EndOfStreamException(); pos+=got; }
    }
    static long Next(BinaryReader stream, long last) {
        long offset=stream.ReadInt64();
        if(offset<=last || offset>Total) throw new InvalidDataException("Invalid delta offset");
        return offset;
    }
    public static int Main(string[] args) {
        if(args.Length!=3 || (args[0]!="pack" && args[0]!="unpack")) return 2;
        bool pack=args[0]=="pack"; string dir=Path.GetFullPath(args[1]), delta=Path.GetFullPath(args[2]);
        if(!pack) Directory.CreateDirectory(dir);
        var timer=Stopwatch.StartNew(); Console.WriteLine("START "+DateTime.UtcNow.ToString("o"));
        long changed=0, offset=0, cursor=-1;
        using(var deltaStream=new FileStream(delta,pack?FileMode.CreateNew:FileMode.Open,pack?FileAccess.Write:FileAccess.Read))
        using(var writer=pack?new BinaryWriter(deltaStream):null)
        using(var reader=pack?null:new BinaryReader(deltaStream))
        using(var sha=new SHA256Cng()) {
            if(pack) {writer.Write(Magic);writer.Write(Total);}
            else {if(Encoding.ASCII.GetString(reader.ReadBytes(8))!="MBINPUT1" || reader.ReadInt64()!=Total)
                    throw new InvalidDataException("Invalid archive"); cursor=Next(reader,-1);}
            byte[] actual=new byte[13*32768], refbytes=new byte[actual.Length];
            for(int part=0;part<200;part++) {
                string name=part.ToString("D3",CultureInfo.InvariantCulture)+".bin";
                using(var f=new FileStream(Path.Combine(dir,name),pack?FileMode.Open:FileMode.CreateNew,pack?FileAccess.Read:FileAccess.Write,pack?FileShare.Read:FileShare.None,1024*1024,FileOptions.SequentialScan))
                {
                    if(pack && f.Length!=13L*PartRows) throw new InvalidDataException("Wrong part length");
                    if(!pack && new DriveInfo(Path.GetPathRoot(dir)).AvailableFreeSpace<12L*1024*1024*1024+13L*PartRows) throw new IOException("disk_floor");
                    for(int i=0;i<PartRows;) {
                        int rows=Math.Min(32768,PartRows-i),n=rows*13;
                        Reference(refbytes,rows,(long)part*PartRows+i);
                        if(pack) {
                            ReadFully(f,actual,n);
                            for(int j=0;j<n;j++) if(actual[j]!=refbytes[j]) { writer.Write(offset+j);writer.Write(actual[j]);changed++; }
                        } else {
                            while(cursor<offset+n) {refbytes[cursor-offset]=reader.ReadByte();changed++;cursor=Next(reader,cursor);}
                            f.Write(refbytes,0,n);
                        }
                        sha.TransformBlock(pack?actual:refbytes,0,n,null,0);offset+=n;i+=rows;
                    }
                    if(!pack) f.Flush(true);
                }
            }
            if(offset!=Total) throw new InvalidDataException("Wrong final length");
            sha.TransformFinalBlock(new byte[0],0,0);
            if(pack){writer.Write(Total);writer.Write(sha.Hash);writer.Flush();deltaStream.Flush(true);}
            else if(cursor!=Total || Hex(reader.ReadBytes(32))!=Hex(sha.Hash) || deltaStream.Position!=deltaStream.Length) throw new InvalidDataException("Archive checksum mismatch");
            Console.WriteLine("raw_sha256="+Hex(sha.Hash)+" bytes="+offset+" literal_corrections="+changed);
        }
        Console.WriteLine("END "+DateTime.UtcNow.ToString("o")+" duration_s "+timer.Elapsed.TotalSeconds.ToString("F3",CultureInfo.InvariantCulture));
        return 0;
    }
}
