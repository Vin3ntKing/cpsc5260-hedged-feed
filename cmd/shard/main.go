package main

import (
	"flag"
	"log"
	"net"

	"github.com/Vin3ntKing/cpsc5260-hedged-feed/internal/feed"
)

func main() {
	id := flag.Int("id", -1, "shard ID (0, 1 or 2)")
	seed := flag.Uint64("seed", 5260, "synthetic catalog seed")
	listen := flag.String("listen", "127.0.0.1:0", "listen address")
	enableDelay := flag.Bool("enable-delay", false, "allow local PUT /delay?ms=N for experiments")
	flag.Parse()
	if *id < 0 || *id >= feed.ShardCount {
		log.Fatal("specify -id 0, 1 or 2")
	}
	handler := feed.Shard(*id, *seed)
	if *enableDelay {
		host, _, err := net.SplitHostPort(*listen)
		if err != nil || !net.ParseIP(host).IsLoopback() {
			log.Fatal("-enable-delay requires a loopback IP address")
		}
		handler = withDelayControl(handler)
	}
	log.Fatal(feed.Serve(*listen, handler))
}
