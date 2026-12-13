/* Bounded text reader. LMOD builds with -mgeneral-regs-only, so no libc,
 * FPU context or locale dependency. All spans end at an explicit limit. */
struct span { const u8 *p, *end; };
static int space(u8 c) { return c==' ' || c=='\t'; }
static void skip(struct span *s)
{
    while(s->p<s->end && space(*s->p)) ++s->p;
}
static int match(struct span *s,const char *word)
{
    const u8 *p=s->p;
    while(*word) if(p==s->end || *p++!=(u8)*word++) return 0;
    if(p<s->end && !space(*p)) return 0;
    s->p=p;
    skip(s);
    return 1;
}
static int digit(u8 c) { return c>='0' && c<='9'; }

/* Keep 14 significant digits and track discarded nonzero digits. Reject out-of-range
 * samples before rounding, including non-unit domains. */
static int component(struct span *s,u16 *out,int endpoint)
{
    skip(s);
    const u8 *p=s->p;
    int neg=p<s->end && *p=='-', point=0, places=0, digits=0;
    if(p<s->end && (*p=='+' || neg)) p++;
    u64 value=0;
    int tail=0;
    while(p<s->end) {
        if(!point && *p=='.') { point=1; ++p; continue; }
        if(!digit(*p)) break;
        if(value>=10000000000000ULL) {
            tail|=*p!='0';
            places--;
        } else value=value*10+(*p-'0');
        p++;
        places+=point;
        digits++;
    }
    if(!digits || (neg && value)) return -1;
    if(p<s->end && (*p=='e' || *p=='E')) {
        ++p;
        int sign=p<s->end && *p=='-', exp=0;
        if(p<s->end && (sign || *p=='+')) ++p;
        if(p==s->end || !digit(*p)) return -1;
        while(p<s->end && digit(*p)) {
            exp=10*exp+(*p++-'0');
            if(exp>99) return -1;
        }
        places+=sign ? exp : -exp;
    }
    if(p<s->end && !space(*p)) return -1;
    s->p=p;
    if(!value) { *out=0; return endpoint==1 ? -1 : 0; }
    if(endpoint==0 || places<0) return -1;
    if(places>19) { *out=0; return endpoint==1 ? -1 : 0; }
    u64 scale=1;
    while(places--) scale*=10;
    if(value>scale || (value==scale && tail) || (endpoint==1 && value!=scale)) return -1;
    u64 scaled=value*65535, q=scaled/scale, rem=scaled-q*scale;
    *out=q+(rem>scale/2 || (rem && rem==scale/2 && (tail || (q&1))));
    return 0;
}

static int title_utf8(u16 *dst,struct span s)
{
    unsigned n=0;
    while(s.p<s.end) {
        u32 c=*s.p++;
        if(c>=128) {
            if(c<194 || c>244) return -1;
            unsigned len=c<224 ? 1 : c<240 ? 2 : 3;
            u32 min=len==1 ? 128 : len==2 ? 2048 : 65536;
            c&=127>>(len+1);
            for(unsigned i=0;i<len;i++) {
                if(s.p==s.end || (*s.p&192)!=128) return -1;
                c=(c<<6)|(*s.p++&63);
            }
            if(c<min || (c>=0xd800 && c<=0xdfff) || c>0x10ffff) return -1;
        }
        if(c<32 || c==127 || c=='"') return -1;
        if(n+(c>65535 ? 2 : 1)>31) break;
        if(c>65535) {
            c-=65536;
            dst[n++]=0xd800+(c>>10);
            c=0xdc00+(c&1023);
        }
        dst[n++]=c;
    }
    while(n<32) dst[n++]=0;
    return dst[0] ? 0 : -1;
}

/* V3.7 11d2268c0/11d227260. Accept only the tested unit input domain.
 * r->name is prefilled from the DFS basename. */
static int parse_cube(const u8 *p,u32 bytes,struct row *r,u8 *dst,u32 capacity_left,u8 *style)
{
    const u8 *end=p+bytes;
    u32 seen=0,used=0;
    *style=0;
    if(bytes>=3 && p[0]==239 && p[1]==187 && p[2]==191) p+=3;
    while(p<end) {
        const u8 *start=p,*limit=0;
        int quoted=0;
        while(p<end && *p!='\n' && *p!='\r') {
            if(!*p || p-start>=4096) return -1;
            if(*p=='"') quoted=!quoted;
            if(*p=='#' && !quoted && !limit) limit=p;
            p++;
        }
        struct span s={start,limit ? limit : p};
        while(p<end && (*p=='\n'||*p=='\r')) ++p;
        skip(&s);
        if(s.p==s.end) {
            if(limit && !used) {
                struct span tag={limit,p};
                while(tag.end>tag.p && (tag.end[-1]=='\n'||tag.end[-1]=='\r')) --tag.end;
                if(match(&tag,"#LUMIXPHOTOSTYLE")) {
                    if(match(&tag,"STD")) *style=0;
                    else if(match(&tag,"VLOG")) *style=10;
                    else return -1;
                    if(tag.p!=tag.end || (seen&16)) return -1;
                    seen|=16;
                }
            }
            continue;
        }
        while(s.end>s.p && space(s.end[-1])) --s.end;
        if(!used && match(&s,"TITLE")) {
            if((seen&1) || s.p==s.end) return -1;
            if(*s.p=='"') {
                ++s.p;
                if(s.p==s.end || s.end[-1]!='"') return -1;
                --s.end;
            }
            if(s.p!=s.end && title_utf8(r->name,s)) return -1;
            seen|=1;
            continue;
        }
        if(!used && match(&s,"LUT_3D_SIZE")) {
            if(seen&2) return -1;
            if(match(&s,"9")) r->n=9;
            else if(match(&s,"17")) r->n=17;
            else if(match(&s,"33")) r->n=33;
            else return -1;
            r->bytes=6*r->n*r->n*r->n;
            if(r->bytes>capacity_left) return -1;
            seen|=2;
        } else {
            int domain=-1;
            if(!used && match(&s,"DOMAIN_MIN")) domain=0;
            else if(!used && match(&s,"DOMAIN_MAX")) domain=1;
            if(domain>=0) {
                if(seen&(4u<<domain)) return -1;
                seen|=4u<<domain;
            } else if(!(seen&2) || used>=r->bytes) return -1;
            for(unsigned i=0;i<3;i++) {
                u16 v;
                if(component(&s,&v,domain)) return -1;
                if(domain<0) { dst[used++]=v; dst[used++]=v>>8; }
            }
            skip(&s);
        }
        if(s.p!=s.end) return -1;
    }
    if(!(seen&2) || used!=r->bytes || !r->name[0]) return -1;
    r->crc=crc(dst,used);
    return 0;
}
