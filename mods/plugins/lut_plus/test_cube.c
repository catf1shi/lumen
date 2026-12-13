#define LUTPLUS_HOST
#include "lut_plus.c"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static u8 text[RAW_LIMIT+1],rgb[RGB_MAX+1],style;
static struct row r;
static int parse(const char *header,const char *line,unsigned rows,unsigned limit)
{
    size_t n=strlen(header);
    memcpy(text,header,n);
    for(unsigned i=0;i<rows;i++) {
        assert(n+strlen(line)<sizeof(text));
        memcpy(text+n,line,strlen(line));
        n+=strlen(line);
    }
    memset(&r,0,sizeof r);
    r.name[0]='Z';
    rgb[limit]=0xab;
    int rc=parse_cube(text,n,&r,rgb,limit,&style);
    assert(rgb[limit]==0xab);
    return rc;
}
int main(void)
{
    const char *nine="LUT_3D_SIZE 9\n";
    assert(!parse("\xef\xbb\xbf#LUMIXPHOTOSTYLE VLOG\r\nTITLE \"琥珀 #1\" # tail\r"
                  "DOMAIN_MIN 0 0 0\nDOMAIN_MAX 1.0 1e0 1\nLUT_3D_SIZE 9\n",
                  "-0.0 5e-1 +1 # pixel\n",729,4374));
    assert(r.n==9 && r.bytes==4374 && style==10 && r.name[0]==0x7425 && r.name[3]=='#');
    assert(!memcmp(rgb,"\0\0\0\x80\xff\xff",6));
    assert(!parse("#LUMIXPHOTOSTYLE STD\nLUT_3D_SIZE 17\n","0.11249999999999999 1 0\n",4913,RGB_MAX));
    assert(style==0 && r.name[0]=='Z' && rgb[0]==0xcd && rgb[1]==0x1c);
    assert(!parse("LUT_3D_SIZE 33\n",".25 .5 .75\r\n",35937,RGB_MAX));
    assert(r.bytes==RGB_MAX && rgb[RGB_MAX-1]==191);
    assert(parse(nine,"0 0 1\n",729,4373));
    assert(parse(nine,"0 0 1\n",728,RGB_MAX));
    assert(parse(nine,"0 0 1\n",730,RGB_MAX));
    const char *invalid[]={"nan 0 1","0 -1 0","1.000000000000001 0 1",
        "0 0 1 0","0 0 1e999","1e+ 0 0","0 1","0 0.1.2 1"};
    for(unsigned i=0;i<LENGTH(invalid);i++) {
        char line[64];
        snprintf(line,sizeof line,"%s\n",invalid[i]);
        assert(parse(nine,line,729,RGB_MAX));
    }
    const char *headers[]={"LUT_3D_SIZE 65\n","LUT_1D_SIZE 9\n",
        "LUT_3D_SIZE 9\nDOMAIN_MAX 1 1 2\n","DOMAIN_MIN 0 0 1e-20\nLUT_3D_SIZE 9\n",
        "TITLE \"\xc0\x80\"\nLUT_3D_SIZE 9\n","LUT_3D_SIZE 9\nLUT_3D_SIZE 9\n"};
    for(unsigned i=0;i<LENGTH(headers);i++) assert(parse(headers[i],"0 0 1\n",729,RGB_MAX));
    struct raw_bank b={.number=8};
    u32 n=0;
    for(int i=41;i;i--) {
        char name[64];
        snprintf(name,sizeof name,"%02d.CuB",i);
        insert_name(&b,&n,name);
    }
    insert_name(&b,&n,"01.cub");
    insert_name(&b,&n,"00 Long Name.cube");
    insert_name(&b,&n,"../bad.cube");
    insert_name(&b,&n,".ignored.cube");
    assert(n==39 && !strcmp(b.file[0].name,"00 Long Name.cube") && !strcmp(b.file[38].name,"38.CuB"));
    raw=&b;
    count=1;
    list_labels(1);
    assert(bank_number(1)==8 && labels[1][5]=='8');
    list_labels(0);
    assert(labels[1][5]=='8' && labels[0][0]=='S');
}
