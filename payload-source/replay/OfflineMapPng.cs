using System;
using System.Buffers.Binary;
using System.IO;
using System.IO.Compression;

namespace ClassicUO.Game.UI.Gumps
{
    // Offline RPV Player experimental RGBA map-cache encoder.
    // No image decoding or third-party library. Packed pixels are 0xAABBGGRR.
    internal static class OfflineMapPng
    {
        private static readonly uint[] CrcTable = MakeTable();
        private static uint[] MakeTable()
        {
            var t = new uint[256];
            for (uint i=0;i<256;i++)
            {
                uint c=i;
                for(int j=0;j<8;j++) c=(c&1)!=0 ? 0xedb88320U^(c>>1) : c>>1;
                t[i]=c;
            }
            return t;
        }
        internal static int CheckedPixelCount(int width,int height)
        {
            if(width<=0||height<=0||width>16384||height>16384|| (long)width*height>100_000_000)
                throw new ArgumentOutOfRangeException("map dimensions");
            return checked(width*height);
        }
        private static void Chunk(Stream stream, ReadOnlySpan<byte> tag, ReadOnlySpan<byte> data)
        {
            Span<byte> word=stackalloc byte[4];
            BinaryPrimitives.WriteUInt32BigEndian(word,(uint)data.Length);
            stream.Write(word);stream.Write(tag);stream.Write(data);
            uint crc=0xffffffff;
            foreach(byte v in tag)crc=CrcTable[(crc^v)&255]^(crc>>8);
            foreach(byte v in data)crc=CrcTable[(crc^v)&255]^(crc>>8);
            BinaryPrimitives.WriteUInt32BigEndian(word,~crc);stream.Write(word);
        }
        private sealed class Idat : Stream
        {
            private readonly Stream target;
            private readonly byte[] buffer=new byte[65536];
            private int used;
            internal Idat(Stream target){this.target=target;}
            public override bool CanRead=>false;
            public override bool CanSeek=>false;
            public override bool CanWrite=>true;
            public override long Length=>throw new NotSupportedException();
            public override long Position {get=>throw new NotSupportedException();set=>throw new NotSupportedException();}
            public override int Read(byte[] b,int o,int n)=>throw new NotSupportedException();
            public override long Seek(long o,SeekOrigin w)=>throw new NotSupportedException();
            public override void SetLength(long n)=>throw new NotSupportedException();
            public override void Write(byte[] b,int o,int n)=>Write(b.AsSpan(o,n));
            public override void Write(ReadOnlySpan<byte> input)
            {
                while(!input.IsEmpty)
                {
                    int n=Math.Min(buffer.Length-used,input.Length);
                    input[..n].CopyTo(buffer.AsSpan(used));used+=n;input=input[n..];
                    if(used==buffer.Length)Flush();
                }
            }
            public override void Flush(){if(used!=0){Chunk(target,"IDAT"u8,buffer.AsSpan(0,used));used=0;}}
            protected override void Dispose(bool disposing){if(disposing)Flush();base.Dispose(disposing);}
        }
        internal static void Write(Stream stream,int width,int height,ReadOnlySpan<uint> pixels)
        {
            if(pixels.Length!=CheckedPixelCount(width,height))throw new ArgumentException("pixel count");
            stream.Write(new byte[]{137,80,78,71,13,10,26,10});
            Span<byte> header=stackalloc byte[13];header.Clear();
            BinaryPrimitives.WriteInt32BigEndian(header,width);
            BinaryPrimitives.WriteInt32BigEndian(header[4..],height);
            header[8]=8;header[9]=6;Chunk(stream,"IHDR"u8,header);
            using(var idat=new Idat(stream))
            {
                using(var z=new ZLibStream(idat,CompressionLevel.Optimal,leaveOpen:true))
                {
                    var row=new byte[checked(width*4+1)];
                    for(int y=0;y<height;y++)
                    {
                        for(int x=0;x<width;x++)
                        {
                            uint p=pixels[y*width+x];
                            // Match transparent-color clearing in the old encoder.
                            if((p>>24)==0)p=0;
                            BinaryPrimitives.WriteUInt32LittleEndian(row.AsSpan(1+x*4),p);
                        }
                        z.Write(row);
                    }
                }
            }
            Chunk(stream,"IEND"u8,ReadOnlySpan<byte>.Empty);
        }
        internal static void WriteAtomic(string path,int width,int height,ReadOnlySpan<uint> pixels)
        {
            string temp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
            try
            {
                using(var output=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                    Write(output,width,height,pixels);
                try{File.Move(temp,path,false);}
                catch(IOException) when(File.Exists(path)){} // Another map job won.
            }
            finally{if(File.Exists(temp))File.Delete(temp);}
        }
    }
}
